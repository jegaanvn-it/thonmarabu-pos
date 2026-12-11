from __future__ import annotations

from datetime import UTC, date, datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from app import models
from app.services import audit_service
from app.services.auth_service import LastActiveOwnerError
from app.services.credential_security import hash_password
from app.services.permissions import MANAGE_USERS, AuthorizationError, require_permission
from app.services.service_transactions import begin_immediate
from app.services.session_state import revoke_user_sessions


class UserNotFoundError(LookupError):
    pass


def _now() -> datetime:
    return datetime.now(UTC)


def _load_actor(session: Session, actor: models.User) -> models.User:
    current = session.scalar(
        select(models.User)
        .options(joinedload(models.User.role).joinedload(models.Role.permissions))
        .where(models.User.id == actor.id)
    )
    if current is None or not current.is_active or current.must_change_password:
        raise AuthorizationError("active Owner authentication is required")
    if current.role.name != "Owner":
        raise AuthorizationError("only the Owner may manage users")
    return current


def _target_user(session: Session, user_id: int) -> models.User:
    target = session.scalar(
        select(models.User).options(joinedload(models.User.role)).where(models.User.id == user_id)
    )
    if target is None:
        raise UserNotFoundError(f"user {user_id} was not found")
    return target


@require_permission(MANAGE_USERS)
def list_users(session: Session, *, actor: models.User) -> list[models.User]:
    """List staff for the Owner user-management screen."""
    _load_actor(session, actor)
    return list(
        session.scalars(
            select(models.User)
            .options(joinedload(models.User.role))
            .order_by(models.User.name, models.User.user_code)
        ).all()
    )


def _assert_final_owner_remains(
    session: Session,
    actor_id: int,
    target: models.User,
    *,
    new_role: models.Role | None = None,
    new_active: bool | None = None,
) -> None:
    target_was_active_owner = target.is_active and target.role.name == "Owner"
    target_will_be_active_owner = (target.is_active if new_active is None else new_active) and (
        target.role if new_role is None else new_role
    ).name == "Owner"
    if not target_was_active_owner or target_will_be_active_owner:
        return

    other_active_owners = (
        session.scalar(
            select(func.count())
            .select_from(models.User)
            .join(models.Role)
            .where(
                models.Role.name == "Owner",
                models.User.is_active.is_(True),
                models.User.id != target.id,
            )
        )
        or 0
    )
    if other_active_owners == 0:
        audit_service.log(
            session,
            user_id=actor_id,
            action="last_active_owner_change_rejected",
            entity="users",
            entity_id=target.user_code,
            old_value={"role": target.role.name, "is_active": target.is_active},
            new_value={
                "role": (target.role if new_role is None else new_role).name,
                "is_active": target.is_active if new_active is None else new_active,
            },
            reason="Operation would leave no active Owner",
            now=_now(),
        )
        session.commit()
        raise LastActiveOwnerError("At least one active Owner must remain")


@require_permission(MANAGE_USERS)
def create_user(
    session: Session,
    *,
    actor: models.User,
    user_code: str,
    name: str,
    role_name: str,
    password: str,
    joining_date: date,
) -> int:
    password_hash = hash_password(password)
    begin_immediate(session)
    try:
        owner = _load_actor(session, actor)
        role = session.scalar(select(models.Role).where(models.Role.name == role_name))
        if role is None:
            raise ValueError(f"unknown role: {role_name}")
        user = models.User(
            user_code=user_code,
            name=name,
            password_hash=password_hash,
            role=role,
            joining_date=joining_date,
            is_active=True,
            must_change_password=True,
        )
        session.add(user)
        session.flush()
        audit_service.log(
            session,
            user_id=owner.id,
            action="user_created",
            entity="users",
            entity_id=user.user_code,
            new_value={
                "name": user.name,
                "role": role.name,
                "is_active": user.is_active,
                "joining_date": user.joining_date,
            },
            reason="Owner created user",
        )
        user_id = user.id
        session.commit()
        return user_id
    except Exception:
        session.rollback()
        raise


@require_permission(MANAGE_USERS)
def edit_user(
    session: Session,
    *,
    actor: models.User,
    user_id: int,
    name: str,
) -> None:
    begin_immediate(session)
    try:
        owner = _load_actor(session, actor)
        target = _target_user(session, user_id)
        old_value = {"name": target.name}
        target.name = name
        audit_service.log(
            session,
            user_id=owner.id,
            action="user_updated",
            entity="users",
            entity_id=target.user_code,
            old_value=old_value,
            new_value={"name": target.name},
            reason="Owner updated user details",
        )
        session.commit()
    except Exception:
        session.rollback()
        raise


@require_permission(MANAGE_USERS)
def change_user_role(
    session: Session,
    *,
    actor: models.User,
    user_id: int,
    role_name: str,
) -> None:
    begin_immediate(session)
    try:
        owner = _load_actor(session, actor)
        target = _target_user(session, user_id)
        new_role = session.scalar(select(models.Role).where(models.Role.name == role_name))
        if new_role is None:
            raise ValueError(f"unknown role: {role_name}")
        _assert_final_owner_remains(session, owner.id, target, new_role=new_role)
        old_role_name = target.role.name
        target.role = new_role
        audit_service.log(
            session,
            user_id=owner.id,
            action="user_role_changed",
            entity="users",
            entity_id=target.user_code,
            old_value={"role": old_role_name},
            new_value={"role": new_role.name},
            reason="Owner changed user role",
        )
        session.commit()
        revoke_user_sessions(target.id)
    except LastActiveOwnerError:
        raise
    except Exception:
        session.rollback()
        raise


@require_permission(MANAGE_USERS)
def set_user_active(
    session: Session,
    *,
    actor: models.User,
    user_id: int,
    is_active: bool,
) -> None:
    begin_immediate(session)
    try:
        owner = _load_actor(session, actor)
        target = _target_user(session, user_id)
        _assert_final_owner_remains(session, owner.id, target, new_active=is_active)
        old_active = target.is_active
        target.is_active = is_active
        audit_service.log(
            session,
            user_id=owner.id,
            action="user_activated" if is_active else "user_disabled",
            entity="users",
            entity_id=target.user_code,
            old_value={"is_active": old_active},
            new_value={"is_active": is_active},
            reason="Owner changed user active status",
        )
        session.commit()
        if not is_active:
            revoke_user_sessions(target.id)
    except LastActiveOwnerError:
        raise
    except Exception:
        session.rollback()
        raise


@require_permission(MANAGE_USERS)
def reset_user_password(
    session: Session,
    *,
    actor: models.User,
    user_id: int,
    temporary_password: str,
) -> None:
    """Reset a staff account's password to a temporary password and require change on login."""
    password_hash = hash_password(temporary_password)
    begin_immediate(session)
    try:
        owner = _load_actor(session, actor)
        target = _target_user(session, user_id)
        if target.id == owner.id:
            raise ValueError("Use password change to update your own signed-in Owner password.")
        target.password_hash = password_hash
        target.must_change_password = True
        target.failed_attempts = 0
        target.locked_until = None
        audit_service.log(
            session,
            user_id=owner.id,
            action="user_password_reset",
            entity="users",
            entity_id=target.user_code,
            new_value={"must_change_password": True},
            reason="Owner reset staff temporary password",
            now=_now(),
        )
        session.commit()
        revoke_user_sessions(target.id)
    except Exception:
        session.rollback()
        raise


@require_permission(MANAGE_USERS)
def unlock_user(
    session: Session,
    *,
    actor: models.User,
    user_id: int,
) -> None:
    """Clear failed login and approval PIN lockouts for a staff account."""
    begin_immediate(session)
    try:
        owner = _load_actor(session, actor)
        target = _target_user(session, user_id)
        target.failed_attempts = 0
        target.locked_until = None
        target.pin_failed_attempts = 0
        target.pin_locked_until = None
        audit_service.log(
            session,
            user_id=owner.id,
            action="user_unlocked",
            entity="users",
            entity_id=target.user_code,
            reason="Owner cleared account lockout",
            now=_now(),
        )
        session.commit()
    except Exception:
        session.rollback()
        raise
