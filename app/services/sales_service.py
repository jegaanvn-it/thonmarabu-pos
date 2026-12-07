from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload, selectinload

from app import models
from app.core.canonical_hash import canonical_hash, canonical_json
from app.services import audit_service, billing_service
from app.services.billing_errors import (
    BillNotFoundError,
    BillStateError,
    StaleBillVersionError,
)
from app.services.financial_integrity_service import append_entry, invoice_payload
from app.services.permissions import (
    CREATE_BILLS,
    MANAGE_SETTINGS,
    AuthorizationError,
    has_permission,
    require_permission,
)
from app.services.service_transactions import begin_immediate

IST = timezone(timedelta(hours=5, minutes=30), name="Asia/Kolkata")


class SalesError(Exception):
    """Base error for completed-sale operations."""


class FinalizationError(SalesError):
    pass


class IdempotencyConflictError(FinalizationError):
    pass


class ClockRollbackError(FinalizationError):
    pass


def _utc_now(value: datetime | None) -> datetime:
    current = value or datetime.now(UTC)
    if current.tzinfo is None or current.utcoffset() is None:
        raise ValueError("sale timestamps must be timezone-aware")
    return current.astimezone(UTC)


def _actor(session: Session, actor_id: int) -> models.User:
    actor = session.scalar(
        select(models.User)
        .options(joinedload(models.User.role).joinedload(models.Role.permissions))
        .where(models.User.id == actor_id)
    )
    if actor is None or not has_permission(actor, CREATE_BILLS):
        raise AuthorizationError(f"permission required: {CREATE_BILLS}")
    return actor


def _normalize_payments(payments: list[dict[str, Any]], actor_id: int) -> list[dict[str, Any]]:
    if not isinstance(payments, list):
        raise FinalizationError("payments must be a list")
    normalized: list[dict[str, Any]] = []
    for payment in payments:
        if not isinstance(payment, dict):
            raise FinalizationError("each payment must be an object")
        method = payment.get("method")
        amount = payment.get("amount_paise")
        if method not in {"cash", "upi", "card"}:
            raise FinalizationError("payment method must be cash, UPI or card")
        if isinstance(amount, bool) or not isinstance(amount, int) or amount <= 0:
            raise FinalizationError("payment amounts must be positive integer paise")
        reference = payment.get("reference")
        if reference is not None:
            if not isinstance(reference, str) or len(reference.strip()) > 128:
                raise FinalizationError("payment reference must be at most 128 characters")
            reference = reference.strip() or None
        if method == "cash":
            tendered = payment.get("tendered_paise")
            if isinstance(tendered, bool) or not isinstance(tendered, int) or tendered < amount:
                raise FinalizationError("cash tendered must be integer paise at least equal to applied cash")
            confirmed_by = None
            change = tendered - amount
        else:
            if payment.get("manual_confirmation") is not True:
                raise FinalizationError("UPI/card payment requires cashier manual confirmation")
            tendered = None
            change = 0
            confirmed_by = actor_id
        normalized.append(
            {
                "method": method,
                "amount_paise": amount,
                "tendered_paise": tendered,
                "change_paise": change,
                "reference": reference,
                "recorded_by_user_id": actor_id,
                "confirmed_by_user_id": confirmed_by,
            }
        )
    return normalized


def financial_year_for(timestamp: datetime) -> str:
    if timestamp.tzinfo is None or timestamp.utcoffset() is None:
        raise ValueError("financial year requires a timezone-aware timestamp")
    local = timestamp.astimezone(IST)
    start_year = local.year if local.month >= 4 else local.year - 1
    return f"{start_year % 100:02d}-{(start_year + 1) % 100:02d}"


def _invoice_fingerprint(bill_id: int, version: int, payments: list[dict]) -> str:
    return canonical_hash({"bill_id": bill_id, "expected_version": version, "payments": payments})


def _validate_discount(session: Session, bill: models.Bill, subtotal: int) -> None:
    if bill.discount_input_type is None:
        if bill.discount_paise:
            raise FinalizationError("bill discount metadata is missing")
        return
    try:
        amount = billing_service._revalidate_discount_for_subtotal(
            session, bill, subtotal_paise=subtotal
        )
    except Exception as error:
        raise FinalizationError(f"discount approval is no longer valid: {error}") from error
    if amount != bill.discount_paise:
        raise FinalizationError("bill discount changed; refresh and approve it again")


@require_permission(CREATE_BILLS)
def finalize_bill(
    session: Session,
    *,
    actor: models.User,
    bill_id: int,
    expected_version: int,
    idempotency_key: str,
    payments: list[dict[str, Any]],
    now: datetime | None = None,
) -> int:
    """Finalize a draft and its payment split as one SQLite immediate transaction."""
    finalized_at = _utc_now(now)
    if isinstance(expected_version, bool) or not isinstance(expected_version, int) or expected_version < 1:
        raise FinalizationError("expected bill version must be a positive integer")
    if not isinstance(idempotency_key, str) or not idempotency_key.strip() or len(idempotency_key) > 128:
        raise FinalizationError("a valid idempotency key is required")
    key = idempotency_key.strip()
    begin_immediate(session)
    try:
        current_actor = _actor(session, actor.id)
        normalized_payments = _normalize_payments(payments, current_actor.id)
        fingerprint = _invoice_fingerprint(bill_id, expected_version, normalized_payments)
        existing = session.scalar(select(models.Invoice).where(models.Invoice.bill_id == bill_id))
        if existing is not None:
            if existing.finalize_key != key or existing.finalize_fingerprint != fingerprint:
                raise IdempotencyConflictError("bill was already finalized with a different request")
            session.commit()
            return existing.id

        bill = session.scalar(
            select(models.Bill)
            .options(
                selectinload(models.Bill.items)
                .joinedload(models.BillItem.product)
                .joinedload(models.Product.category)
            )
            .where(models.Bill.id == bill_id)
        )
        if bill is None:
            raise BillNotFoundError(f"bill {bill_id} was not found")
        if bill.version != expected_version:
            raise StaleBillVersionError(
                f"bill changed; reopen it (current version {bill.version})"
            )
        if bill.status != "draft":
            raise BillStateError("resume a held bill before finalizing it")
        if current_actor.id not in {bill.created_by_user_id, bill.current_operator_user_id}:
            raise AuthorizationError("only the current bill operator may finalize this bill")
        if not bill.items:
            raise FinalizationError("an empty bill cannot be finalized")

        active_day = session.scalar(
            select(models.BusinessDay).where(models.BusinessDay.status == "open")
        )
        shift = session.get(models.Shift, bill.shift_id)
        if (
            active_day is None
            or active_day.id != bill.business_day_id
            or shift is None
            or shift.status != "open"
            or shift.business_day_id != active_day.id
        ):
            raise FinalizationError("bill requires an open shift on the currently open business day")

        subtotal = 0
        for line in bill.items:
            product = line.product
            if (
                product is None
                or not product.is_active
                or not product.is_available
                or product.category is None
                or not product.category.is_active
            ):
                raise FinalizationError(
                    f"unavailable item {line.product_code_snapshot} must be removed before finalization"
                )
            line_total = line.quantity * line.unit_price_paise
            if line.quantity <= 0 or line.line_total_paise != line_total:
                raise FinalizationError("bill line quantity or amount is inconsistent")
            subtotal += line_total
        if subtotal != bill.subtotal_paise or bill.final_total_paise != subtotal - bill.discount_paise:
            raise FinalizationError("bill totals are inconsistent; refresh the bill before finalizing")
        if bill.discount_paise < 0 or bill.discount_paise > subtotal:
            raise FinalizationError("discount cannot exceed the subtotal")
        _validate_discount(session, bill, subtotal)

        paid = sum(item["amount_paise"] for item in normalized_payments)
        if paid != bill.final_total_paise:
            if bill.final_total_paise == 0 and not normalized_payments:
                pass
            else:
                raise FinalizationError("payment amounts must equal the final total exactly")

        latest = session.scalar(select(func.max(models.Invoice.finalized_at)))
        if latest is not None and finalized_at < latest:
            raise ClockRollbackError("system clock is earlier than the last completed sale timestamp")
        fy = financial_year_for(finalized_at)
        counter = session.get(models.InvoiceCounter, fy)
        if counter is None:
            number = 1
            session.add(models.InvoiceCounter(financial_year=fy, next_number=2))
        else:
            number = counter.next_number
            counter.next_number = number + 1
        day_counter = session.get(models.DailyReceiptCounter, active_day.id)
        if day_counter is None:
            token = 1
            session.add(models.DailyReceiptCounter(business_day_id=active_day.id, next_number=2))
        else:
            token = day_counter.next_number
            day_counter.next_number = token + 1
        settings_row = session.get(models.ReceiptSettings, 1)
        prefix = settings_row.reference_prefix if settings_row is not None else "TM"
        invoice_number = f"{prefix}/{fy}/{number:06d}"
        cashier_name = session.scalar(
            select(models.User.name).where(models.User.id == bill.created_by_user_id)
        ) or "Unknown cashier"
        receipt = {
            "label": "SALES RECEIPT — NOT A TAX INVOICE",
            "reference": invoice_number,
            "daily_token": token,
            "timestamp_ist": finalized_at.astimezone(IST).isoformat(timespec="seconds"),
            "cashier": cashier_name,
            "bill_type": bill.bill_type,
            "items": [
                {
                    "code": line.product_code_snapshot,
                    "name": line.product_name_snapshot,
                    "quantity": line.quantity,
                    "unit_price_paise": line.unit_price_paise,
                    "line_total_paise": line.line_total_paise,
                }
                for line in bill.items
            ],
            "subtotal_paise": subtotal,
            "discount_paise": bill.discount_paise,
            "final_total_paise": bill.final_total_paise,
            "payments": [
                {
                    "method": item["method"],
                    "amount_paise": item["amount_paise"],
                    "change_paise": item["change_paise"],
                    "reference": item["reference"],
                }
                for item in normalized_payments
            ],
        }
        invoice = models.Invoice(
            invoice_uuid=str(uuid.uuid4()),
            bill_id=bill.id,
            invoice_number=invoice_number,
            financial_year=fy,
            invoice_sequence=number,
            daily_token=token,
            finalize_key=key,
            finalize_fingerprint=fingerprint,
            business_day_id=active_day.id,
            shift_id=shift.id,
            created_by_user_id=bill.created_by_user_id,
            finalized_by_user_id=current_actor.id,
            business_date=active_day.business_date,
            bill_type=bill.bill_type,
            subtotal_paise=subtotal,
            discount_paise=bill.discount_paise,
            final_total_paise=bill.final_total_paise,
            calculation_version="v1_no_tax",
            receipt_label="SALES RECEIPT — NOT A TAX INVOICE",
            receipt_data=canonical_json(receipt),
            finalized_at=finalized_at,
        )
        session.add(invoice)
        session.flush()
        session.refresh(bill, attribute_names=["finalized_at", "updated_at"])
        for line in bill.items:
            session.add(
                models.InvoiceItem(
                    invoice_id=invoice.id,
                    source_bill_item_id=line.id,
                    product_id=line.product_id,
                    category_id_snapshot=line.product.category_id,
                    category_name_snapshot=line.product.category.name,
                    line_number=line.line_number,
                    product_code_snapshot=line.product_code_snapshot,
                    product_name_snapshot=line.product_name_snapshot,
                    quantity=line.quantity,
                    unit_price_paise=line.unit_price_paise,
                    line_total_paise=line.line_total_paise,
                )
            )
        for payment in normalized_payments:
            session.add(models.Payment(invoice_id=invoice.id, created_at=finalized_at, **payment))
        session.flush()

        append_entry(
            session,
            entity_type="invoice",
            entity_id=invoice.id,
            payload=invoice_payload(session, invoice),
            now=finalized_at,
        )
        audit_service.log(
            session,
            user_id=current_actor.id,
            action="sale_finalized",
            entity="invoices",
            entity_id=invoice.id,
            new_value={
                "invoice_number": invoice_number,
                "bill_id": bill.id,
                "subtotal_paise": subtotal,
                "discount_paise": bill.discount_paise,
                "final_total_paise": bill.final_total_paise,
                "calculation_version": "v1_no_tax",
            },
            reason="Cashier completed sale",
            now=finalized_at,
        )
        invoice_id = invoice.id
        session.commit()
        return invoice_id
    except Exception:
        session.rollback()
        raise


@require_permission(MANAGE_SETTINGS)
def set_receipt_prefix(
    session: Session,
    *,
    actor: models.User,
    prefix: str,
    reason: str,
    now: datetime | None = None,
) -> None:
    changed_at = _utc_now(now)
    normalized_prefix = prefix.strip().upper() if isinstance(prefix, str) else ""
    normalized_reason = reason.strip() if isinstance(reason, str) else ""
    if not normalized_prefix or len(normalized_prefix) > 12 or not normalized_prefix.isalnum():
        raise FinalizationError("receipt prefix must be 1–12 letters or digits")
    if not normalized_reason:
        raise FinalizationError("reason is required to change the receipt prefix")
    begin_immediate(session)
    try:
        current_actor = _actor(session, actor.id)
        if current_actor.role.name != "Owner":
            raise AuthorizationError("only the Owner may change the receipt prefix")
        row = session.get(models.ReceiptSettings, 1)
        if row is None:
            row = models.ReceiptSettings(id=1, reference_prefix=normalized_prefix)
            session.add(row)
            old_prefix = None
        else:
            old_prefix = row.reference_prefix
            row.reference_prefix = normalized_prefix
            row.updated_by_user_id = current_actor.id
            row.updated_at = changed_at
        audit_service.log(
            session,
            user_id=current_actor.id,
            action="receipt_reference_prefix_changed",
            entity="receipt_settings",
            entity_id=1,
            old_value={"reference_prefix": old_prefix},
            new_value={"reference_prefix": normalized_prefix},
            reason=normalized_reason,
            now=changed_at,
        )
        session.commit()
    except Exception:
        session.rollback()
        raise
