from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app import models
from app.repositories import business_day_repository, shift_repository
from app.services.permissions import (
    CLOSE_OTHER_SHIFT,
    VIEW_OWN_SHIFT_SUMMARY,
    AuthorizationError,
    has_permission,
    require_permission,
)


@require_permission(VIEW_OWN_SHIFT_SUMMARY)
def get_operational_status(
    session: Session,
    *,
    actor: models.User,
) -> tuple[models.BusinessDay | None, models.Shift | None, list[models.Shift]]:
    """Read the active business day and shifts permitted for the signed-in role."""
    current_actor = session.scalar(
        select(models.User)
        .options(joinedload(models.User.role).joinedload(models.Role.permissions))
        .where(models.User.id == actor.id)
    )
    if current_actor is None or not current_actor.is_active:
        raise AuthorizationError("active user authentication is required")
    day = business_day_repository.get_open(session)
    if day is None:
        return None, None, []
    shifts = shift_repository.list_for_business_day(session, day.id)
    own_shift = next(
        (shift for shift in shifts if shift.user_id == current_actor.id and shift.status == "open"),
        None,
    )
    visible = (
        shifts
        if has_permission(current_actor, CLOSE_OTHER_SHIFT)
        else [shift for shift in shifts if shift.user_id == current_actor.id]
    )
    return day, own_shift, visible
