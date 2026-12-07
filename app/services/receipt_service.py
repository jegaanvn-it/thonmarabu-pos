from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from app import models
from app.repositories import billing_repository
from app.services import audit_service
from app.services.billing_errors import (
    BillAccessError,
    BillingValidationError,
    BillNotFoundError,
    BillStateError,
    StaleBillVersionError,
)
from app.services.permissions import (
    ACCESS_OTHER_HELD_BILL,
    REPRINT_BILL,
    AuthorizationError,
    has_permission,
    require_permission,
)
from app.services.service_transactions import begin_immediate


@dataclass(frozen=True, slots=True)
class DraftReceiptLine:
    product_code: str
    name_en: str
    name_ta: str | None
    quantity: int
    unit_price_paise: int
    line_total_paise: int
    unavailable: bool


@dataclass(frozen=True, slots=True)
class DraftReceipt:
    bill_id: int
    bill_reference: str
    bill_version: int
    bill_type: str
    cashier_name: str
    printed_at: datetime
    lines: tuple[DraftReceiptLine, ...]
    subtotal_paise: int
    discount_paise: int
    discount_reason: str | None
    final_total_paise: int
    is_reprint: bool
    attempt_number: int
    document_label: str = "DRAFT — NOT A TAX INVOICE"
    payment_lines: tuple[tuple[str, int, int], ...] = ()


def _utc_now(value: datetime | None) -> datetime:
    current = value or datetime.now(UTC)
    if current.tzinfo is None or current.utcoffset() is None:
        raise ValueError("receipt timestamps must be timezone-aware")
    return current.astimezone(UTC)


def _get_actor(session: Session, actor_id: int) -> models.User:
    current_actor = session.scalar(
        select(models.User)
        .options(joinedload(models.User.role).joinedload(models.Role.permissions))
        .where(models.User.id == actor_id)
    )
    if current_actor is None or not has_permission(current_actor, REPRINT_BILL):
        raise AuthorizationError(f"permission required: {REPRINT_BILL}")
    return current_actor


def _check_bill_and_access(
    session: Session,
    *,
    actor: models.User,
    bill_id: int,
    expected_version: int,
    reason: str | None,
) -> tuple[models.Bill, str | None]:
    bill = billing_repository.get_bill_for_update(session, bill_id)
    if bill is None:
        raise BillNotFoundError(f"bill {bill_id} was not found")
    if bill.invoice is not None:
        raise BillStateError("use the completed sale receipt for a finalized bill")
    if bill.status not in {"draft", "held"}:
        raise BillStateError("only draft or held bills can be printed")
    if bill.version != expected_version:
        raise StaleBillVersionError(
            f"bill changed; reopen the preview (current version {bill.version})"
        )
    cross_cashier = actor.id not in {bill.created_by_user_id, bill.current_operator_user_id}
    if not cross_cashier:
        return bill, None
    if bill.status != "held" or not has_permission(actor, ACCESS_OTHER_HELD_BILL):
        raise BillAccessError(
            "another cashier's bill can only be printed while held with permission"
        )
    normalized_reason = reason.strip() if isinstance(reason, str) else ""
    if not normalized_reason:
        raise BillAccessError("a reason is required to print another cashier's held bill")
    return bill, normalized_reason


def _next_attempt_number(session: Session, bill_id: int) -> int:
    previous_count = int(
        session.scalar(
            select(func.coalesce(func.max(models.BillPrintAttempt.attempt_number), 0)).where(
                models.BillPrintAttempt.bill_id == bill_id
            )
        )
        or 0
    )
    return previous_count + 1


def _receipt_data(
    session: Session,
    *,
    bill: models.Bill,
    printed_at: datetime,
    attempt_number: int,
) -> DraftReceipt:
    cashier_name = session.scalar(
        select(models.User.name).where(models.User.id == bill.created_by_user_id)
    )
    return DraftReceipt(
        bill_id=bill.id,
        bill_reference=f"DRAFT-{bill.bill_uuid[:8].upper()}",
        bill_version=bill.version,
        bill_type=bill.bill_type,
        cashier_name=cashier_name or "Unknown cashier",
        printed_at=printed_at,
        lines=tuple(
            DraftReceiptLine(
                product_code=item.product_code_snapshot,
                name_en=item.product_name_snapshot,
                name_ta=item.product_name_ta_snapshot,
                quantity=item.quantity,
                unit_price_paise=item.unit_price_paise,
                line_total_paise=item.line_total_paise,
                unavailable=item.is_unavailable,
            )
            for item in bill.items
        ),
        subtotal_paise=bill.subtotal_paise,
        discount_paise=bill.discount_paise,
        discount_reason=bill.discount_reason,
        final_total_paise=bill.final_total_paise,
        is_reprint=attempt_number > 1,
        attempt_number=attempt_number,
    )


@require_permission(REPRINT_BILL)
def preview_draft_print(
    session: Session,
    *,
    actor: models.User,
    bill_id: int,
    expected_version: int,
    reason: str | None = None,
    now: datetime | None = None,
) -> DraftReceipt:
    """Return a print preview without recording or changing the bill."""
    current = _utc_now(now)
    if isinstance(expected_version, bool) or not isinstance(expected_version, int):
        raise BillingValidationError("bill version must be an integer")
    current_actor = _get_actor(session, actor.id)
    bill, _normalized_reason = _check_bill_and_access(
        session,
        actor=current_actor,
        bill_id=bill_id,
        expected_version=expected_version,
        reason=reason,
    )
    return _receipt_data(
        session,
        bill=bill,
        printed_at=current,
        attempt_number=_next_attempt_number(session, bill.id),
    )


@require_permission(REPRINT_BILL)
def register_draft_print(
    session: Session,
    *,
    actor: models.User,
    bill_id: int,
    expected_version: int,
    printer_name: str,
    reason: str | None = None,
    confirm_reprint: bool = False,
    now: datetime | None = None,
) -> DraftReceipt:
    """Persist print intent atomically before Windows receives a draft print job."""
    current = _utc_now(now)
    printer = printer_name.strip() if isinstance(printer_name, str) else ""
    if not printer or len(printer) > 256:
        raise BillingValidationError("Select an installed Windows printer before printing.")
    if isinstance(expected_version, bool) or not isinstance(expected_version, int):
        raise BillingValidationError("bill version must be an integer")

    begin_immediate(session)
    try:
        current_actor = _get_actor(session, actor.id)
        bill, normalized_reason = _check_bill_and_access(
            session,
            actor=current_actor,
            bill_id=bill_id,
            expected_version=expected_version,
            reason=reason,
        )
        attempt_number = _next_attempt_number(session, bill.id)
        if attempt_number > 1 and not confirm_reprint:
            raise BillingValidationError(
                "A previous print attempt exists. Review the reprint warning and confirm before printing."
            )
        attempt = models.BillPrintAttempt(
            bill_id=bill.id,
            actor_user_id=current_actor.id,
            attempt_number=attempt_number,
            bill_version=bill.version,
            is_reprint=attempt_number > 1,
            printer_name=printer,
            created_at=current,
        )
        session.add(attempt)
        session.flush()
        audit_service.log(
            session,
            user_id=current_actor.id,
            action="draft_receipt_print_requested",
            entity="bills",
            entity_id=bill.id,
            old_value={"status": bill.status, "version": bill.version},
            new_value={
                "print_attempt_id": attempt.id,
                "attempt_number": attempt_number,
                "printer_name": printer,
            },
            reason=normalized_reason or ("intentional reprint" if attempt_number > 1 else None),
            now=current,
        )

        receipt = _receipt_data(
            session,
            bill=bill,
            printed_at=current,
            attempt_number=attempt_number,
        )
        session.commit()
        return receipt
    except Exception:
        session.rollback()
        raise


@require_permission(REPRINT_BILL)
def preview_invoice_print(
    session: Session,
    *,
    actor: models.User,
    invoice_id: int,
    now: datetime | None = None,
) -> DraftReceipt:
    """Build a completed sales receipt preview without recording a print attempt."""
    printed_at = _utc_now(now)
    _get_actor(session, actor.id)
    invoice = session.scalar(
        select(models.Invoice)
        .options(
            joinedload(models.Invoice.bill),
            joinedload(models.Invoice.items),
            joinedload(models.Invoice.payments),
        )
        .where(models.Invoice.id == invoice_id)
    )
    if invoice is None:
        raise BillNotFoundError(f"completed sale {invoice_id} was not found")
    attempt_number = int(
        session.scalar(
            select(func.coalesce(func.max(models.InvoicePrintAttempt.attempt_number), 0)).where(
                models.InvoicePrintAttempt.invoice_id == invoice.id
            )
        )
        or 0
    ) + 1
    cashier_name = session.scalar(
        select(models.User.name).where(models.User.id == invoice.created_by_user_id)
    ) or "Unknown cashier"
    return DraftReceipt(
        bill_id=invoice.bill_id,
        bill_reference=invoice.invoice_number,
        bill_version=invoice.bill.version,
        bill_type=invoice.bill_type,
        cashier_name=cashier_name,
        printed_at=printed_at,
        lines=tuple(
            DraftReceiptLine(
                product_code=item.product_code_snapshot,
                name_en=item.product_name_snapshot,
                name_ta=None,
                quantity=item.quantity,
                unit_price_paise=item.unit_price_paise,
                line_total_paise=item.line_total_paise,
                unavailable=False,
            )
            for item in invoice.items
        ),
        subtotal_paise=invoice.subtotal_paise,
        discount_paise=invoice.discount_paise,
        discount_reason=invoice.bill.discount_reason,
        final_total_paise=invoice.final_total_paise,
        is_reprint=attempt_number > 1,
        attempt_number=attempt_number,
        document_label=invoice.receipt_label,
        payment_lines=tuple(
            (payment.method.upper(), payment.amount_paise, payment.change_paise)
            for payment in invoice.payments
        ),
    )


@require_permission(REPRINT_BILL)
def register_invoice_print(
    session: Session,
    *,
    actor: models.User,
    invoice_id: int,
    printer_name: str,
    confirm_reprint: bool = False,
    now: datetime | None = None,
) -> DraftReceipt:
    """Record a completed receipt print attempt before handing it to Windows."""
    printed_at = _utc_now(now)
    printer = printer_name.strip() if isinstance(printer_name, str) else ""
    if not printer or len(printer) > 256:
        raise BillingValidationError("Select an installed Windows printer before printing.")
    begin_immediate(session)
    try:
        current_actor = _get_actor(session, actor.id)
        invoice = session.scalar(
            select(models.Invoice)
            .options(
                joinedload(models.Invoice.bill),
                joinedload(models.Invoice.items),
                joinedload(models.Invoice.payments),
            )
            .where(models.Invoice.id == invoice_id)
        )
        if invoice is None:
            raise BillNotFoundError(f"completed sale {invoice_id} was not found")
        attempt_number = _next_invoice_print_attempt(session, invoice.id)
        if attempt_number > 1 and not confirm_reprint:
            raise BillingValidationError(
                "A previous print attempt exists. Confirm before printing another copy."
            )
        attempt = models.InvoicePrintAttempt(
            invoice_id=invoice.id,
            actor_user_id=current_actor.id,
            attempt_number=attempt_number,
            printer_name=printer,
            created_at=printed_at,
        )
        session.add(attempt)
        session.flush()
        audit_service.log(
            session,
            user_id=current_actor.id,
            action="sales_receipt_print_requested",
            entity="invoices",
            entity_id=invoice.id,
            new_value={
                "invoice_number": invoice.invoice_number,
                "attempt_number": attempt_number,
                "printer_name": printer,
            },
            reason="intentional completed-sale receipt print" if attempt_number > 1 else None,
            now=printed_at,
        )
        session.commit()
        return preview_invoice_print(
            session,
            actor=current_actor,
            invoice_id=invoice.id,
            now=printed_at,
        )
    except Exception:
        session.rollback()
        raise


def _next_invoice_print_attempt(session: Session, invoice_id: int) -> int:
    return int(
        session.scalar(
            select(func.coalesce(func.max(models.InvoicePrintAttempt.attempt_number), 0)).where(
                models.InvoicePrintAttempt.invoice_id == invoice_id
            )
        )
        or 0
    ) + 1
