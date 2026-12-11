from __future__ import annotations

import csv
from datetime import UTC, date, datetime, time, timedelta, timezone
from decimal import Decimal
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from app import models
from app.services.permissions import (
    APPROVE_CANCELLATION,
    REQUEST_CANCELLATION,
    VIEW_OWN_SHIFT_SUMMARY,
    VIEW_SALES_REPORTS,
    AuthorizationError,
    has_permission,
    require_permission,
)

IST = timezone(timedelta(hours=5, minutes=30), name="Asia/Kolkata")


def _utc_bounds(start_date: date, end_date: date) -> tuple[datetime, datetime]:
    if isinstance(start_date, datetime) or isinstance(end_date, datetime):
        raise TypeError("report filters must be calendar dates")
    if start_date > end_date:
        raise ValueError("report start date must not follow end date")
    start = datetime.combine(start_date, time.min, tzinfo=IST).astimezone(UTC)
    end = datetime.combine(end_date + timedelta(days=1), time.min, tzinfo=IST).astimezone(UTC)
    return start, end


def _current_actor(session: Session, actor_id: int) -> models.User:
    actor = session.scalar(
        select(models.User)
        .options(joinedload(models.User.role).joinedload(models.Role.permissions))
        .where(models.User.id == actor_id)
    )
    if actor is None or not has_permission(actor, VIEW_OWN_SHIFT_SUMMARY):
        raise AuthorizationError(f"permission required: {VIEW_OWN_SHIFT_SUMMARY}")
    return actor


@require_permission(VIEW_OWN_SHIFT_SUMMARY)
def get_sales_report(
    session: Session,
    *,
    actor: models.User,
    start_date: date,
    end_date: date,
) -> dict:
    """Return totals in paise; gross means pre-discount item value."""
    current_actor = _current_actor(session, actor.id)
    start, end = _utc_bounds(start_date, end_date)
    query = select(models.Invoice).where(
        models.Invoice.finalized_at >= start,
        models.Invoice.finalized_at < end,
    )
    all_sales = has_permission(current_actor, VIEW_SALES_REPORTS)
    if not all_sales:
        query = query.where(models.Invoice.finalized_by_user_id == current_actor.id)
    invoices = session.scalars(query.order_by(models.Invoice.finalized_at)).all()
    invoice_ids = [invoice.id for invoice in invoices]
    refunds_query = select(models.Refund).where(
        models.Refund.created_at >= start,
        models.Refund.created_at < end,
    )
    if not all_sales:
        own_shift_ids = select(models.Shift.id).where(models.Shift.user_id == current_actor.id)
        refunds_query = refunds_query.where(models.Refund.shift_id.in_(own_shift_ids))
    refunds = session.scalars(refunds_query).all()

    gross = sum(invoice.subtotal_paise for invoice in invoices)
    discounts = sum(invoice.discount_paise for invoice in invoices)
    completed = sum(invoice.final_total_paise for invoice in invoices)
    refund_total = sum(refund.amount_paise for refund in refunds)
    cancellations_query = (
        select(models.CancellationRequest.invoice_id)
        .join(models.Invoice, models.Invoice.id == models.CancellationRequest.invoice_id)
        .where(
            models.CancellationRequest.status == "approved",
            models.CancellationRequest.decided_at >= start,
            models.CancellationRequest.decided_at < end,
        )
    )
    if not all_sales:
        cancellations_query = cancellations_query.where(
            models.Invoice.finalized_by_user_id == current_actor.id
        )
    cancelled_invoice_ids = set(session.scalars(cancellations_query).all())

    payment_totals = {method: 0 for method in ("cash", "upi", "card")}
    refund_method_totals = {method: 0 for method in ("cash", "upi", "card")}
    for refund in refunds:
        refund_method_totals[refund.method] += refund.amount_paise
    if invoice_ids:
        payments = session.scalars(
            select(models.Payment).where(models.Payment.invoice_id.in_(invoice_ids))
        ).all()
        for payment in payments:
            payment_totals[payment.method] += payment.amount_paise

    item_totals: dict[tuple[str, str, str], dict] = {}
    category_totals: dict[tuple[int, str], int] = {}
    if invoice_ids:
        lines = session.scalars(
            select(models.InvoiceItem).where(models.InvoiceItem.invoice_id.in_(invoice_ids))
        ).all()
        for line in lines:
            key = (
                line.product_code_snapshot,
                line.product_name_snapshot,
                line.category_name_snapshot,
            )
            row = item_totals.setdefault(
                key,
                {
                    "product_code": line.product_code_snapshot,
                    "product_name": line.product_name_snapshot,
                    "category_name": line.category_name_snapshot,
                    "quantity": 0,
                    "gross_paise": 0,
                },
            )
            row["quantity"] += line.quantity
            row["gross_paise"] += line.line_total_paise
            category_key = (line.category_id_snapshot, line.category_name_snapshot)
            category_totals[category_key] = category_totals.get(category_key, 0) + line.line_total_paise

    if all_sales:
        grouped = session.execute(
            select(
                models.User.id,
                models.User.name,
                func.sum(models.Invoice.final_total_paise),
                func.count(models.Invoice.id),
            )
            .join(models.Invoice, models.Invoice.finalized_by_user_id == models.User.id)
            .where(models.Invoice.finalized_at >= start, models.Invoice.finalized_at < end)
            .group_by(models.User.id, models.User.name)
            .order_by(models.User.name)
        ).all()
        cashier_totals = [
            {"user_id": row[0], "name": row[1], "total_paise": int(row[2] or 0), "bill_count": row[3]}
            for row in grouped
        ]
    else:
        cashier_totals = [{"user_id": current_actor.id, "name": current_actor.name, "total_paise": completed, "bill_count": len(invoices)}]

    shift_ids = {invoice.shift_id for invoice in invoices}
    shift_performance = []
    if shift_ids:
        shifts = session.scalars(
            select(models.Shift)
            .options(joinedload(models.Shift.owner))
            .where(models.Shift.id.in_(shift_ids))
            .order_by(models.Shift.opened_at)
        ).all()
        for shift in shifts:
            shift_sales = sum(invoice.final_total_paise for invoice in invoices if invoice.shift_id == shift.id)
            shift_performance.append(
                {
                    "shift_id": shift.id,
                    "cashier": shift.owner.name,
                    "sales_paise": shift_sales,
                    "expected_cash_paise": shift.expected_cash_paise,
                    "counted_cash_paise": shift.counted_cash_paise,
                    "cash_difference_paise": shift.cash_difference_paise,
                }
            )

    return {
        "start_date": start_date.isoformat(),
        "end_date": end_date.isoformat(),
        "gross_sales_paise": gross,
        "discounts_paise": discounts,
        "sales_after_discount_paise": completed,
        "refunds_paise": refund_total,
        "net_sales_paise": completed - refund_total,
        "completed_bill_count": len(invoices),
        "average_bill_paise": Decimal(completed) / len(invoices) if invoices else Decimal(0),
        "cancelled_bill_count": len(cancelled_invoice_ids),
        "payment_breakdown_paise": payment_totals,
        "refund_breakdown_paise": refund_method_totals,
        "item_sales": list(item_totals.values()),
        "category_sales": [
            {"category_id": category_id, "category_name": name, "gross_paise": amount}
            for (category_id, name), amount in sorted(category_totals.items())
        ],
        "cashier_performance": cashier_totals,
        "shift_performance": shift_performance,
    }


@require_permission(VIEW_OWN_SHIFT_SUMMARY)
def list_sales(
    session: Session,
    *,
    actor: models.User,
    start_date: date,
    end_date: date,
    search: str | None = None,
) -> list[models.Invoice]:
    current_actor = _current_actor(session, actor.id)
    start, end = _utc_bounds(start_date, end_date)
    statement = (
        select(models.Invoice)
        .options(
            joinedload(models.Invoice.creator),
            joinedload(models.Invoice.finalizer),
            joinedload(models.Invoice.payments),
            joinedload(models.Invoice.refunds),
        )
        .where(models.Invoice.finalized_at >= start, models.Invoice.finalized_at < end)
    )
    if not has_permission(current_actor, VIEW_SALES_REPORTS):
        statement = statement.where(models.Invoice.finalized_by_user_id == current_actor.id)
    invoices = list(
        session.scalars(statement.order_by(models.Invoice.finalized_at.desc())).unique().all()
    )
    query = search.strip().casefold() if isinstance(search, str) else ""
    if not query:
        return invoices
    filtered: list[models.Invoice] = []
    for invoice in invoices:
        methods = " ".join(payment.method for payment in invoice.payments)
        references = " ".join(payment.reference or "" for payment in invoice.payments)
        haystack = " ".join(
            (
                invoice.invoice_number,
                str(invoice.daily_token),
                invoice.bill_type,
                invoice.finalizer.name,
                invoice.finalizer.user_code,
                methods,
                references,
            )
        ).casefold()
        if query in haystack:
            filtered.append(invoice)
    return filtered


@require_permission(VIEW_OWN_SHIFT_SUMMARY)
def get_invoice(session: Session, *, actor: models.User, invoice_id: int) -> models.Invoice:
    current_actor = _current_actor(session, actor.id)
    invoice = session.scalar(select(models.Invoice).where(models.Invoice.id == invoice_id))
    if invoice is None:
        raise LookupError(f"completed sale {invoice_id} was not found")
    if (
        not has_permission(current_actor, VIEW_SALES_REPORTS)
        and invoice.finalized_by_user_id != current_actor.id
    ):
        raise AuthorizationError("this completed sale is outside your report access")
    return invoice


@require_permission(VIEW_OWN_SHIFT_SUMMARY)
def get_invoice_details(session: Session, *, actor: models.User, invoice_id: int) -> dict:
    """Return full transaction breakdown (items, payments, refunds, void status) for an invoice."""
    current_actor = _current_actor(session, actor.id)
    invoice = session.scalar(
        select(models.Invoice)
        .options(
            joinedload(models.Invoice.creator),
            joinedload(models.Invoice.finalizer),
            joinedload(models.Invoice.items),
            joinedload(models.Invoice.payments),
            joinedload(models.Invoice.refunds),
        )
        .where(models.Invoice.id == invoice_id)
    )
    if invoice is None:
        raise LookupError(f"completed sale {invoice_id} was not found")
    if (
        not has_permission(current_actor, VIEW_SALES_REPORTS)
        and invoice.finalized_by_user_id != current_actor.id
    ):
        raise AuthorizationError("this completed sale is outside your report access")

    cancellations = session.scalars(
        select(models.CancellationRequest)
        .where(models.CancellationRequest.invoice_id == invoice.id)
        .order_by(models.CancellationRequest.created_at)
    ).all()
    user_ids = {
        *(refund.created_by_user_id for refund in invoice.refunds),
        *(req.requested_by_user_id for req in cancellations),
        *(req.decided_by_user_id for req in cancellations if req.decided_by_user_id is not None),
    }
    user_names: dict[int, str] = {}
    if user_ids:
        for user in session.scalars(select(models.User).where(models.User.id.in_(user_ids))).all():
            user_names[user.id] = user.name

    refunded_total = sum(refund.amount_paise for refund in invoice.refunds)
    is_voided = any(req.status == "approved" for req in cancellations)
    return {
        "invoice": invoice,
        "creator_name": invoice.creator.name,
        "finalizer_name": invoice.finalizer.name,
        "items": list(invoice.items),
        "payments": list(invoice.payments),
        "refunds": [
            {
                "id": refund.id,
                "amount_paise": refund.amount_paise,
                "method": refund.method,
                "reference": refund.reference,
                "reason": refund.reason,
                "actor_name": user_names.get(refund.created_by_user_id, "Staff"),
                "created_at": refund.created_at,
            }
            for refund in sorted(invoice.refunds, key=lambda entry: entry.created_at)
        ],
        "cancellations": [
            {
                "id": req.id,
                "status": req.status,
                "reason": req.reason,
                "requested_by": user_names.get(req.requested_by_user_id, "Staff"),
                "decided_by": (
                    user_names.get(req.decided_by_user_id, "Staff")
                    if req.decided_by_user_id is not None
                    else None
                ),
                "created_at": req.created_at,
                "decided_at": req.decided_at,
            }
            for req in cancellations
        ],
        "refunded_total_paise": refunded_total,
        "remaining_refundable_paise": max(0, invoice.final_total_paise - refunded_total),
        "is_voided": is_voided,
    }


@require_permission(VIEW_OWN_SHIFT_SUMMARY)
def list_refunds(
    session: Session,
    *,
    actor: models.User,
    start_date: date,
    end_date: date,
) -> list[dict]:
    """Return recorded refunds in the IST date range permitted for the caller."""
    current_actor = _current_actor(session, actor.id)
    start, end = _utc_bounds(start_date, end_date)
    statement = (
        select(models.Refund)
        .options(joinedload(models.Refund.invoice))
        .where(models.Refund.created_at >= start, models.Refund.created_at < end)
    )
    if not has_permission(current_actor, VIEW_SALES_REPORTS):
        own_shift_ids = select(models.Shift.id).where(models.Shift.user_id == current_actor.id)
        statement = statement.where(models.Refund.shift_id.in_(own_shift_ids))
    refunds = list(session.scalars(statement.order_by(models.Refund.created_at.desc())).all())
    actor_ids = {refund.created_by_user_id for refund in refunds}
    actor_names: dict[int, str] = {}
    if actor_ids:
        for user in session.scalars(select(models.User).where(models.User.id.in_(actor_ids))).all():
            actor_names[user.id] = user.name
    return [
        {
            "id": refund.id,
            "invoice_id": refund.invoice_id,
            "invoice_number": refund.invoice.invoice_number,
            "amount_paise": refund.amount_paise,
            "method": refund.method,
            "reference": refund.reference,
            "reason": refund.reason,
            "actor_name": actor_names.get(refund.created_by_user_id, "Staff"),
            "created_at": refund.created_at,
        }
        for refund in refunds
    ]


def list_cancellation_requests(
    session: Session,
    *,
    actor: models.User,
    pending_only: bool = True,
) -> list[models.CancellationRequest]:
    current_actor = _current_actor(session, actor.id)
    statement = select(models.CancellationRequest).options(
        joinedload(models.CancellationRequest.invoice)
    )
    if pending_only:
        statement = statement.where(models.CancellationRequest.status == "pending")
    if not has_permission(current_actor, APPROVE_CANCELLATION):
        if not has_permission(current_actor, REQUEST_CANCELLATION):
            raise AuthorizationError("cancellation request access is not permitted")
        statement = statement.where(
            models.CancellationRequest.requested_by_user_id == current_actor.id
        )
    return list(session.scalars(statement.order_by(models.CancellationRequest.created_at)).all())


@require_permission(VIEW_OWN_SHIFT_SUMMARY)
def export_sales_csv(
    session: Session,
    *,
    actor: models.User,
    start_date: date,
    end_date: date,
    destination: Path,
) -> Path:
    report = get_sales_report(
        session,
        actor=actor,
        start_date=start_date,
        end_date=end_date,
    )
    target = destination.expanduser().resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("w", newline="", encoding="utf-8-sig") as stream:
        writer = csv.writer(stream)
        writer.writerow(["THONMARABU POS Sales Report", report["start_date"], report["end_date"]])
        writer.writerow(["Gross sales (paise)", report["gross_sales_paise"]])
        writer.writerow(["Discounts (paise)", report["discounts_paise"]])
        writer.writerow(["Sales after discount (paise)", report["sales_after_discount_paise"]])
        writer.writerow(["Refunds (paise)", report["refunds_paise"]])
        writer.writerow(["Net sales (paise)", report["net_sales_paise"]])
        writer.writerow([])
        writer.writerow(["Product code", "Product", "Quantity", "Gross (paise)"])
        for item in report["item_sales"]:
            writer.writerow([item["product_code"], item["product_name"], item["quantity"], item["gross_paise"]])
    return target
