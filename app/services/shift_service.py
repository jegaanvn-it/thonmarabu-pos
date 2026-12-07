from __future__ import annotations

from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from app import models
from app.repositories import business_day_repository, shift_repository
from app.services import audit_service
from app.services.business_day_service import NoOpenBusinessDayError, _utc_now
from app.services.permissions import (
    CLOSE_OTHER_SHIFT,
    MANAGE_OWN_SHIFT,
    AuthorizationError,
    has_permission,
    require_permission,
)
from app.services.service_transactions import begin_immediate


class ShiftError(Exception):
    """Base exception for shift operations."""


class UserAlreadyHasOpenShiftError(ShiftError):
    pass


class ShiftNotFoundError(ShiftError):
    pass


class ShiftAlreadyClosedError(ShiftError):
    pass


class ShiftValidationError(ShiftError):
    pass


class OpenBillsPreventShiftCloseError(ShiftError):
    pass


def _current_actor(session: Session, actor_id: int, permission: str) -> models.User:
    actor = session.scalar(
        select(models.User)
        .options(joinedload(models.User.role).joinedload(models.Role.permissions))
        .where(models.User.id == actor_id)
    )
    if actor is None or not has_permission(actor, permission):
        raise AuthorizationError(f"permission required: {permission}")
    return actor


@require_permission(MANAGE_OWN_SHIFT)
def open_shift(
    session: Session,
    *,
    actor: models.User,
    opening_cash_paise: int | None = None,
    now: datetime | None = None,
) -> int:
    opened_at = _utc_now(now)
    _validate_cash(opening_cash_paise, field_name="opening cash")
    begin_immediate(session)
    try:
        shift_owner = _current_actor(session, actor.id, MANAGE_OWN_SHIFT)
        business_day = business_day_repository.get_open(session)
        if business_day is None:
            raise NoOpenBusinessDayError("open a business day before opening a shift")

        existing_shift = shift_repository.get_open_for_user(session, shift_owner.id)
        if existing_shift is not None:
            raise UserAlreadyHasOpenShiftError("this user already has an open shift")

        shift = models.Shift(
            business_day_id=business_day.id,
            user_id=shift_owner.id,
            status="open",
            opened_at=opened_at,
            opening_cash_paise=opening_cash_paise,
            forced=False,
        )
        shift_repository.add(session, shift)
        audit_service.log(
            session,
            user_id=shift_owner.id,
            action="shift_opened",
            entity="shifts",
            entity_id=shift.id,
            new_value={
                "business_day_id": business_day.id,
                "user_id": shift_owner.id,
                "opened_at": opened_at,
                "status": "open",
                "opening_cash_paise": opening_cash_paise,
            },
            reason="User opened own shift",
            now=opened_at,
        )
        shift_id = shift.id
        session.commit()
        return shift_id
    except IntegrityError as error:
        session.rollback()
        if "shifts.user_id" in str(error):
            raise UserAlreadyHasOpenShiftError(
                "this user already has an open shift"
            ) from error
        raise
    except Exception:
        session.rollback()
        raise


@require_permission(MANAGE_OWN_SHIFT)
def close_shift(
    session: Session,
    *,
    actor: models.User,
    shift_id: int,
    reason: str | None = None,
    counted_cash_paise: int | None = None,
    cash_difference_reason: str | None = None,
    now: datetime | None = None,
) -> None:
    closed_at = _utc_now(now)
    if reason is not None and not isinstance(reason, str):
        raise ShiftValidationError("close reason must be text")
    normalized_reason = reason.strip() if reason is not None else None
    if cash_difference_reason is not None and not isinstance(cash_difference_reason, str):
        raise ShiftValidationError("cash difference explanation must be text")
    normalized_difference_reason = (
        cash_difference_reason.strip() if cash_difference_reason is not None else None
    )

    begin_immediate(session)
    try:
        closer = _current_actor(session, actor.id, MANAGE_OWN_SHIFT)
        shift = shift_repository.get_by_id(session, shift_id)
        if shift is None:
            raise ShiftNotFoundError(f"shift {shift_id} was not found")
        if shift.status != "open":
            raise ShiftAlreadyClosedError(f"shift {shift_id} is already closed")
        if closed_at < shift.opened_at:
            raise ShiftValidationError("shift cannot close before its opening time")

        closing_another_user_shift = shift.user_id != closer.id
        if closing_another_user_shift:
            if not has_permission(closer, CLOSE_OTHER_SHIFT):
                raise AuthorizationError(
                    f"permission required: {CLOSE_OTHER_SHIFT}"
                )
            if not normalized_reason:
                raise ShiftValidationError(
                    "a reason is required when closing another user's shift"
                )
        if shift_repository.count_active_bills(session, shift.id):
            raise OpenBillsPreventShiftCloseError(
                "discard all draft and held bills before closing this shift"
            )
        _validate_cash(counted_cash_paise, field_name="counted cash")
        if shift.opening_cash_paise is None:
            raise ShiftValidationError("expected cash cannot be calculated for this shift")
        cash_sales = int(
            session.scalar(
                select(func.coalesce(func.sum(models.Payment.amount_paise), 0))
                .join(models.Invoice, models.Invoice.id == models.Payment.invoice_id)
                .where(
                    models.Invoice.shift_id == shift.id,
                    models.Payment.method == "cash",
                )
            )
            or 0
        )
        cash_refunds = int(
            session.scalar(
                select(func.coalesce(func.sum(models.Refund.amount_paise), 0)).where(
                    models.Refund.shift_id == shift.id,
                    models.Refund.method == "cash",
                )
            )
            or 0
        )
        expected_cash = shift.opening_cash_paise + cash_sales - cash_refunds
        if expected_cash < 0:
            raise ShiftValidationError("cash payouts exceed the recorded opening cash and sales")
        difference = counted_cash_paise - expected_cash
        if difference and not (normalized_difference_reason or normalized_reason):
            raise ShiftValidationError(
                "a reason is required when counted cash differs from expected cash"
            )
        explanation = normalized_difference_reason or normalized_reason

        shift.status = "closed"
        shift.closed_at = closed_at
        shift.closed_by_user_id = closer.id
        shift.close_reason = normalized_reason
        shift.counted_cash_paise = counted_cash_paise
        shift.expected_cash_paise = expected_cash
        shift.cash_difference_paise = difference
        shift.cash_difference_reason = explanation if difference else None
        shift.forced = closing_another_user_shift
        session.flush()
        audit_service.log(
            session,
            user_id=closer.id,
            action=(
                "shift_closed_by_manager"
                if closing_another_user_shift
                else "shift_closed"
            ),
            entity="shifts",
            entity_id=shift.id,
            old_value={
                "status": "open",
                "user_id": shift.user_id,
            },
            new_value={
                "status": "closed",
                "user_id": shift.user_id,
                "closed_by_user_id": closer.id,
                "closed_at": closed_at,
                "counted_cash_paise": counted_cash_paise,
                "expected_cash_paise": expected_cash,
                "cash_difference_paise": difference,
                "cash_difference_reason": shift.cash_difference_reason,
                "forced": closing_another_user_shift,
            },
            reason=normalized_reason or "User closed own shift",
            now=closed_at,
        )
        session.commit()
    except Exception:
        session.rollback()
        raise


def _validate_cash(value: int | None, *, field_name: str) -> None:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ShiftValidationError(
            f"{field_name} must be a non-negative integer number of paise"
        )
