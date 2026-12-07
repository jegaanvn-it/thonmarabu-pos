from __future__ import annotations

from datetime import UTC, date, datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from app import models
from app.core.canonical_hash import canonical_json
from app.repositories import business_day_repository, shift_repository
from app.services import audit_service
from app.services.financial_integrity_service import append_entry, verify_chain
from app.services.permissions import (
    FINALIZE_DAY,
    OPEN_BUSINESS_DAY,
    AuthorizationError,
    has_permission,
    require_permission,
)
from app.services.service_transactions import begin_immediate

INDIA_TIMEZONE = timezone(timedelta(hours=5, minutes=30), name="IST")


class BusinessDayError(Exception):
    """Base exception for business-day operations."""


class BusinessDayAlreadyOpenError(BusinessDayError):
    pass


class NoOpenBusinessDayError(BusinessDayError):
    pass


class OpenShiftsPreventBusinessDayCloseError(BusinessDayError):
    pass


class HeldBillsPreventBusinessDayCloseError(BusinessDayError):
    pass


class ActiveBillsPreventBusinessDayCloseError(HeldBillsPreventBusinessDayCloseError):
    pass


class PendingCancellationRequestsPreventBusinessDayCloseError(BusinessDayError):
    pass


class FinancialIntegrityCheckFailedError(BusinessDayError):
    pass


class BusinessDayValidationError(BusinessDayError):
    pass


def _utc_now(now: datetime | None) -> datetime:
    current = now or datetime.now(UTC)
    if current.tzinfo is None or current.utcoffset() is None:
        raise ValueError("business-day timestamps must be timezone-aware")
    return current.astimezone(UTC)


def _current_actor(session: Session, actor_id: int, permission: str) -> models.User:
    actor = session.scalar(
        select(models.User)
        .options(joinedload(models.User.role).joinedload(models.Role.permissions))
        .where(models.User.id == actor_id)
    )
    if actor is None or not has_permission(actor, permission):
        raise AuthorizationError(f"permission required: {permission}")
    return actor


@require_permission(OPEN_BUSINESS_DAY)
def open_business_day(
    session: Session,
    *,
    actor: models.User,
    business_date: date | None = None,
    now: datetime | None = None,
) -> int:
    opened_at = _utc_now(now)
    today_ist = opened_at.astimezone(INDIA_TIMEZONE).date()
    proposed_date = business_date if business_date is not None else today_ist
    if isinstance(proposed_date, datetime) or not isinstance(proposed_date, date):
        raise BusinessDayValidationError("business date must be a calendar date")
    begin_immediate(session)
    try:
        owner = _current_actor(session, actor.id, OPEN_BUSINESS_DAY)
        active_day = business_day_repository.get_open(session)
        if active_day is not None:
            raise BusinessDayAlreadyOpenError("a business day is already open")
        if proposed_date != today_ist:
            raise BusinessDayValidationError(
                "business date must be today's date in Asia/Kolkata"
            )
        latest_closed_date = business_day_repository.get_latest_closed_date(session)
        if latest_closed_date is not None and proposed_date <= latest_closed_date:
            raise BusinessDayValidationError(
                "business date must be later than the latest closed business day"
            )

        business_day = models.BusinessDay(
            business_date=proposed_date,
            status="open",
            opened_by_user_id=owner.id,
            opened_at=opened_at,
        )
        business_day_repository.add(session, business_day)
        audit_service.log(
            session,
            user_id=owner.id,
            action="business_day_opened",
            entity="business_days",
            entity_id=business_day.id,
            new_value={
                "business_date": business_day.business_date,
                "status": business_day.status,
                "opened_at": opened_at,
            },
            reason="Owner opened the business day",
            now=opened_at,
        )
        business_day_id = business_day.id
        session.commit()
        return business_day_id
    except IntegrityError as error:
        session.rollback()
        if "business_days.status" in str(error):
            raise BusinessDayAlreadyOpenError(
                "a business day is already open"
            ) from error
        if "business_days.business_date" in str(error):
            raise BusinessDayValidationError(
                "this business date has already been used"
            ) from error
        raise
    except Exception:
        session.rollback()
        raise


@require_permission(FINALIZE_DAY)
def close_business_day(
    session: Session,
    *,
    actor: models.User,
    now: datetime | None = None,
) -> None:
    closed_at = _utc_now(now)
    begin_immediate(session)
    try:
        closer = _current_actor(session, actor.id, FINALIZE_DAY)
        business_day = business_day_repository.get_open(session)
        if business_day is None:
            raise NoOpenBusinessDayError("there is no open business day")
        if closed_at < business_day.opened_at:
            raise BusinessDayValidationError(
                "business day cannot close before its opening time"
            )

        open_shift_count = shift_repository.count_open_for_business_day(
            session,
            business_day.id,
        )
        if open_shift_count:
            raise OpenShiftsPreventBusinessDayCloseError(
                "close all shifts before closing the business day"
            )
        if business_day_repository.count_active_bills(session, business_day.id):
            raise ActiveBillsPreventBusinessDayCloseError(
                "discard all draft and held bills before closing the business day"
            )
        if business_day_repository.count_pending_cancellations(session, business_day.id):
            raise PendingCancellationRequestsPreventBusinessDayCloseError(
                "resolve all pending cancellation requests before closing the business day"
            )
        chain_failure = verify_chain(session)
        if chain_failure is not None:
            raise FinancialIntegrityCheckFailedError(
                f"financial integrity failure at row {chain_failure.row_id}; notify the Owner"
            )

        invoices = session.scalars(
            select(models.Invoice)
            .where(models.Invoice.business_day_id == business_day.id)
            .order_by(models.Invoice.id)
        ).all()
        invoice_ids = [invoice.id for invoice in invoices]
        shift_rows = session.scalars(
            select(models.Shift)
            .where(models.Shift.business_day_id == business_day.id)
            .order_by(models.Shift.id)
        ).all()
        day_refunds = session.scalars(
            select(models.Refund)
            .join(models.Shift, models.Shift.id == models.Refund.shift_id)
            .where(models.Shift.business_day_id == business_day.id)
            .order_by(models.Refund.id)
        ).all()
        payment_rows = (
            session.scalars(
                select(models.Payment)
                .where(models.Payment.invoice_id.in_(invoice_ids))
                .order_by(models.Payment.id)
            ).all()
            if invoice_ids
            else []
        )
        cancellation_ids = session.scalars(
            select(models.CancellationRequest.id)
            .join(models.Invoice, models.Invoice.id == models.CancellationRequest.invoice_id)
            .where(
                models.Invoice.business_day_id == business_day.id,
                models.CancellationRequest.status == "approved",
            )
            .order_by(models.CancellationRequest.id)
        ).all()
        snapshot = {
            "business_day_id": business_day.id,
            "business_date": business_day.business_date,
            "closed_at": closed_at,
            "closed_by_user_id": closer.id,
            "invoice_ids": invoice_ids,
            "invoice_count": len(invoices),
            "gross_sales_paise": sum(invoice.subtotal_paise for invoice in invoices),
            "discounts_paise": sum(invoice.discount_paise for invoice in invoices),
            "sales_after_discount_paise": sum(invoice.final_total_paise for invoice in invoices),
            "refund_ids": [refund.id for refund in day_refunds],
            "refunds_paise": sum(refund.amount_paise for refund in day_refunds),
            "payment_totals_paise": {
                method: sum(payment.amount_paise for payment in payment_rows if payment.method == method)
                for method in ("cash", "upi", "card")
            },
            "cancellation_ids": cancellation_ids,
            "shifts": [
                {
                    "shift_id": shift.id,
                    "user_id": shift.user_id,
                    "expected_cash_paise": shift.expected_cash_paise,
                    "counted_cash_paise": shift.counted_cash_paise,
                    "cash_difference_paise": shift.cash_difference_paise,
                    "cash_difference_reason": shift.cash_difference_reason,
                }
                for shift in shift_rows
            ],
        }
        snapshot_record = models.DayClosingSnapshot(
            business_day_id=business_day.id,
            closed_by_user_id=closer.id,
            snapshot_json=canonical_json(snapshot),
            created_at=closed_at,
        )
        session.add(snapshot_record)
        session.flush()
        append_entry(
            session,
            entity_type="day_closing_snapshot",
            entity_id=snapshot_record.id,
            payload=snapshot,
            now=closed_at,
        )

        business_day.status = "closed"
        business_day.closed_by_user_id = closer.id
        business_day.closed_at = closed_at
        session.flush()
        audit_service.log(
            session,
            user_id=closer.id,
            action="business_day_closed",
            entity="business_days",
            entity_id=business_day.id,
            old_value={"status": "open"},
            new_value={
                "business_date": business_day.business_date,
                "status": business_day.status,
                "closed_at": closed_at,
            },
            reason="Business day closed",
            now=closed_at,
        )
        session.commit()
    except Exception:
        session.rollback()
        raise
