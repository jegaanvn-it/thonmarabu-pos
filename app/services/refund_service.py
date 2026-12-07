from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from app import models
from app.services import audit_service
from app.services.financial_integrity_service import append_entry
from app.services.permissions import (
    APPROVE_CANCELLATION,
    RECORD_REFUND,
    REQUEST_CANCELLATION,
    AuthorizationError,
    has_permission,
    require_permission,
)
from app.services.sales_service import SalesError
from app.services.service_transactions import begin_immediate


class RefundError(SalesError):
    pass


class CancellationError(SalesError):
    pass


def _utc_now(value: datetime | None) -> datetime:
    current = value or datetime.now(UTC)
    if current.tzinfo is None or current.utcoffset() is None:
        raise ValueError("refund timestamps must be timezone-aware")
    return current.astimezone(UTC)


def _actor(session: Session, actor_id: int, permission: str) -> models.User:
    actor = session.scalar(
        select(models.User)
        .options(joinedload(models.User.role).joinedload(models.Role.permissions))
        .where(models.User.id == actor_id)
    )
    if actor is None or not has_permission(actor, permission):
        raise AuthorizationError(f"permission required: {permission}")
    return actor


def _required_reason(reason: str, field: str = "reason") -> str:
    value = reason.strip() if isinstance(reason, str) else ""
    if not value or len(value) > 500:
        raise RefundError(f"{field} is required and must be at most 500 characters")
    return value


def _active_payout_shift(session: Session, actor_id: int) -> tuple[models.BusinessDay, models.Shift]:
    day = session.scalar(select(models.BusinessDay).where(models.BusinessDay.status == "open"))
    shift = session.scalar(
        select(models.Shift)
        .where(models.Shift.user_id == actor_id, models.Shift.status == "open")
        .order_by(models.Shift.id.desc())
    )
    if day is None or shift is None or shift.business_day_id != day.id:
        raise RefundError("a refund requires the actor's open shift on the current business day")
    return day, shift


def _refund_remaining(session: Session, invoice: models.Invoice) -> int:
    already = int(
        session.scalar(
            select(func.coalesce(func.sum(models.Refund.amount_paise), 0)).where(
                models.Refund.invoice_id == invoice.id
            )
        )
        or 0
    )
    return invoice.final_total_paise - already


@require_permission(RECORD_REFUND)
def record_refund(
    session: Session,
    *,
    actor: models.User,
    invoice_id: int,
    amount_paise: int,
    method: str,
    reason: str,
    idempotency_key: str,
    reference: str | None = None,
    now: datetime | None = None,
) -> int:
    timestamp = _utc_now(now)
    normalized_reason = _required_reason(reason, "refund reason")
    if isinstance(amount_paise, bool) or not isinstance(amount_paise, int) or amount_paise <= 0:
        raise RefundError("refund amount must be positive integer paise")
    if method not in {"cash", "upi", "card"}:
        raise RefundError("refund method must be cash, UPI or card")
    if not isinstance(idempotency_key, str) or not idempotency_key.strip() or len(idempotency_key) > 128:
        raise RefundError("a valid refund idempotency key is required")
    key = idempotency_key.strip()
    if reference is not None:
        if not isinstance(reference, str) or len(reference.strip()) > 128:
            raise RefundError("refund reference must be at most 128 characters")
        reference = reference.strip() or None

    begin_immediate(session)
    try:
        current_actor = _actor(session, actor.id, RECORD_REFUND)
        existing = session.scalar(
            select(models.Refund).where(models.Refund.idempotency_key == key)
        )
        if existing is not None:
            if (
                existing.invoice_id != invoice_id
                or existing.amount_paise != amount_paise
                or existing.method != method
                or existing.reason != normalized_reason
                or existing.reference != reference
                or existing.created_by_user_id != current_actor.id
            ):
                raise RefundError("refund idempotency key was reused with different details")
            session.commit()
            return existing.id
        invoice = session.get(models.Invoice, invoice_id)
        if invoice is None:
            raise RefundError("completed sale was not found")
        if session.scalar(
            select(models.CancellationRequest.id).where(
                models.CancellationRequest.invoice_id == invoice.id,
                models.CancellationRequest.status == "approved",
            )
        ) is not None:
            raise RefundError("a cancelled sale cannot receive another refund")
        _, shift = _active_payout_shift(session, current_actor.id)
        remaining = _refund_remaining(session, invoice)
        if amount_paise > remaining:
            raise RefundError("refund exceeds the remaining refundable sale amount")
        refund = models.Refund(
            invoice_id=invoice.id,
            shift_id=shift.id,
            amount_paise=amount_paise,
            method=method,
            reference=reference,
            reason=normalized_reason,
            idempotency_key=key,
            created_by_user_id=current_actor.id,
            created_at=timestamp,
        )
        session.add(refund)
        session.flush()
        payload = {
            "id": refund.id,
            "invoice_id": refund.invoice_id,
            "shift_id": refund.shift_id,
            "amount_paise": refund.amount_paise,
            "method": refund.method,
            "reference": refund.reference,
            "reason": refund.reason,
            "idempotency_key": refund.idempotency_key,
            "created_by_user_id": refund.created_by_user_id,
            "created_at": refund.created_at,
        }
        append_entry(
            session,
            entity_type="refund",
            entity_id=refund.id,
            payload=payload,
            now=timestamp,
        )
        audit_service.log(
            session,
            user_id=current_actor.id,
            action="refund_recorded",
            entity="refunds",
            entity_id=refund.id,
            new_value={
                "invoice_id": invoice.id,
                "invoice_number": invoice.invoice_number,
                "shift_id": shift.id,
                "amount_paise": amount_paise,
                "method": method,
            },
            reason=normalized_reason,
            now=timestamp,
        )
        refund_id = refund.id
        session.commit()
        return refund_id
    except Exception:
        session.rollback()
        raise


@require_permission(REQUEST_CANCELLATION)
def request_cancellation(
    session: Session,
    *,
    actor: models.User,
    invoice_id: int,
    reason: str,
    now: datetime | None = None,
) -> int:
    timestamp = _utc_now(now)
    normalized_reason = _required_reason(reason, "cancellation reason")
    begin_immediate(session)
    try:
        current_actor = _actor(session, actor.id, REQUEST_CANCELLATION)
        invoice = session.get(models.Invoice, invoice_id)
        if invoice is None:
            raise CancellationError("completed sale was not found")
        if session.scalar(
            select(models.CancellationRequest.id).where(
                models.CancellationRequest.invoice_id == invoice.id,
                models.CancellationRequest.status == "approved",
            )
        ) is not None:
            raise CancellationError("sale is already cancelled")
        if session.scalar(
            select(models.Refund.id).where(models.Refund.invoice_id == invoice.id)
        ) is not None:
            raise CancellationError("a refunded sale cannot be cancelled; use the refund history")
        request = models.CancellationRequest(
            invoice_id=invoice.id,
            requested_by_user_id=current_actor.id,
            reason=normalized_reason,
            status="pending",
            created_at=timestamp,
        )
        session.add(request)
        session.flush()
        audit_service.log(
            session,
            user_id=current_actor.id,
            action="cancellation_requested",
            entity="cancellation_requests",
            entity_id=request.id,
            new_value={"invoice_id": invoice.id, "invoice_number": invoice.invoice_number},
            reason=normalized_reason,
            now=timestamp,
        )
        request_id = request.id
        session.commit()
        return request_id
    except Exception:
        session.rollback()
        raise


@require_permission(APPROVE_CANCELLATION)
def decide_cancellation(
    session: Session,
    *,
    actor: models.User,
    request_id: int,
    approve: bool,
    reason: str,
    now: datetime | None = None,
) -> None:
    timestamp = _utc_now(now)
    decision_reason = _required_reason(reason, "decision reason")
    if not isinstance(approve, bool):
        raise CancellationError("approval decision must be true or false")
    begin_immediate(session)
    try:
        approver = _actor(session, actor.id, APPROVE_CANCELLATION)
        request = session.get(models.CancellationRequest, request_id)
        if request is None:
            raise CancellationError("cancellation request was not found")
        if request.status != "pending":
            raise CancellationError("cancellation request was already decided")
        invoice = session.get(models.Invoice, request.invoice_id)
        assert invoice is not None
        payout_shift_id = None
        if approve:
            if session.scalar(
                select(models.Refund.id).where(models.Refund.invoice_id == invoice.id)
            ) is not None:
                raise CancellationError("a refunded sale cannot be cancelled")
            _day, payout_shift = _active_payout_shift(session, approver.id)
            payout_shift_id = payout_shift.id
            payment_rows = session.scalars(
                select(models.Payment)
                .where(models.Payment.invoice_id == invoice.id)
                .order_by(models.Payment.id)
            ).all()
            for index, payment in enumerate(payment_rows, start=1):
                if payment.amount_paise == 0:
                    continue
                refund_key = f"void-{request.id}-{index}"
                refund = models.Refund(
                    invoice_id=invoice.id,
                    shift_id=payout_shift.id,
                    amount_paise=payment.amount_paise,
                    method=payment.method,
                    reference=payment.reference,
                    reason=f"Void {invoice.invoice_number}: {decision_reason}",
                    idempotency_key=refund_key,
                    created_by_user_id=approver.id,
                    created_at=timestamp,
                )
                session.add(refund)
                session.flush()
                refund_payload = {
                    "id": refund.id,
                    "invoice_id": refund.invoice_id,
                    "shift_id": refund.shift_id,
                    "amount_paise": refund.amount_paise,
                    "method": refund.method,
                    "reference": refund.reference,
                    "reason": refund.reason,
                    "idempotency_key": refund.idempotency_key,
                    "created_by_user_id": refund.created_by_user_id,
                    "created_at": refund.created_at,
                }
                append_entry(
                    session,
                    entity_type="refund",
                    entity_id=refund.id,
                    payload=refund_payload,
                    now=timestamp,
                )
            request.payout_shift_id = payout_shift_id
        request.status = "approved" if approve else "rejected"
        request.decided_by_user_id = approver.id
        request.decided_at = timestamp
        session.flush()
        if approve:
            cancellation_payload = {
                "id": request.id,
                "invoice_id": request.invoice_id,
                "requested_by_user_id": request.requested_by_user_id,
                "decided_by_user_id": request.decided_by_user_id,
                "payout_shift_id": request.payout_shift_id,
                "reason": request.reason,
                "status": request.status,
                "created_at": request.created_at,
                "decided_at": request.decided_at,
            }
            append_entry(
                session,
                entity_type="cancellation",
                entity_id=request.id,
                payload=cancellation_payload,
                now=timestamp,
            )
        audit_service.log(
            session,
            user_id=approver.id,
            action="cancellation_approved" if approve else "cancellation_rejected",
            entity="cancellation_requests",
            entity_id=request.id,
            old_value={"status": "pending"},
            new_value={"status": request.status, "invoice_id": invoice.id},
            reason=decision_reason,
            now=timestamp,
        )
        session.commit()
    except Exception:
        session.rollback()
        raise
