from __future__ import annotations

import secrets
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from functools import lru_cache

from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from app import models
from app.core.config import settings
from app.services import audit_service
from app.services.credential_security import (
    InvalidCredentialHashError,
    hash_password,
    hash_pin,
    hash_secret,
    verify_secret,
)
from app.services.service_transactions import begin_immediate
from app.services.session_state import (
    AuthSession,
    PasswordChangeRequiredError,
    resolve_session_user,
    revoke_user_sessions,
    start_auth_session,
)
from app.services.session_state import SessionExpiredError as _SessionExpiredError

SessionExpiredError = _SessionExpiredError


class AuthenticationError(Exception):
    """Base class for expected authentication flow failures."""


class InvalidCredentialsError(AuthenticationError):
    """Credentials are wrong, missing, inactive, or malformed in storage."""


class AccountLockedError(AuthenticationError):
    def __init__(self, locked_until: datetime):
        self.locked_until = locked_until
        super().__init__(f"account is locked until {locked_until.isoformat()}")


class DuplicateBootstrapError(AuthenticationError):
    """An Owner setup has already been completed."""


class RecoveryKeyError(AuthenticationError):
    """A recovery key is missing, invalid, already used, or not confirmed."""


class RecoveryKeyNotConfirmedError(AuthenticationError):
    """The current recovery key must be confirmed before login is enabled."""


class PasswordChangeRequired(PasswordChangeRequiredError, AuthenticationError):
    pass


class LastActiveOwnerError(AuthenticationError):
    """Raised when an operation would leave no active Owner."""


@dataclass(frozen=True, slots=True)
class BootstrapResult:
    user_id: int
    recovery_key: str


def first_run_setup_required(session: Session) -> bool:
    """Return whether this installation still needs its initial Owner account."""
    return (session.scalar(select(func.count()).select_from(models.User)) or 0) == 0


def _utc_now(now: datetime | None = None) -> datetime:
    current = now or datetime.now(UTC)
    if current.tzinfo is None or current.utcoffset() is None:
        raise ValueError("service timestamps must be timezone-aware")
    return current.astimezone(UTC)


def _active_recovery_key(session: Session) -> models.RecoveryKey | None:
    return session.scalar(
        select(models.RecoveryKey)
        .where(models.RecoveryKey.used_at.is_(None))
        .order_by(models.RecoveryKey.id.desc())
        .limit(1)
    )


def _check_recovery_key_lock(
    session: Session,
    key: models.RecoveryKey | None,
    *,
    action: str,
    entity_id: str | int | None,
    now: datetime,
) -> None:
    if key is None:
        return
    if key.locked_until is not None and key.locked_until > now:
        locked_until = key.locked_until
        _audit_failure(
            session,
            user_id=None,
            action=action,
            entity_id=entity_id,
            reason="Recovery key attempted while locked",
            now=now,
            new_value={"failed_attempts": key.failed_attempts, "locked_until": locked_until},
        )
        session.commit()
        raise AccountLockedError(locked_until)
    if key.locked_until is not None:
        key.failed_attempts = 0
        key.locked_until = None


def _record_recovery_key_failure(
    session: Session,
    key: models.RecoveryKey | None,
    *,
    action: str,
    entity_id: str | int | None,
    reason: str,
    now: datetime,
) -> None:
    if key is not None:
        key.failed_attempts += 1
        if key.failed_attempts >= 5:
            key.locked_until = now + timedelta(minutes=5)
    _audit_failure(
        session,
        user_id=None,
        action=action,
        entity_id=entity_id,
        reason=reason,
        now=now,
        new_value=(
            {
                "failed_attempts": key.failed_attempts,
                "locked_until": key.locked_until,
            }
            if key is not None
            else None
        ),
    )
    session.commit()


def _audit_failure(
    session: Session,
    *,
    user_id: int | None,
    action: str,
    entity_id: str | int | None,
    reason: str,
    now: datetime,
    new_value: dict | None = None,
) -> None:
    audit_service.log(
        session,
        user_id=user_id,
        action=action,
        entity="users",
        entity_id=entity_id,
        new_value=new_value,
        reason=reason,
        now=now,
    )


def bootstrap_first_owner(
    session: Session,
    *,
    user_code: str,
    name: str,
    password: str,
    joining_date: date,
    now: datetime | None = None,
) -> BootstrapResult:
    """Create the first Owner and one Argon2id-hashed recovery key atomically."""
    current = _utc_now(now)
    password_hash = hash_password(password)
    begin_immediate(session)
    try:
        user_count = session.scalar(select(func.count()).select_from(models.User)) or 0
        if user_count:
            _audit_failure(
                session,
                user_id=None,
                action="owner_bootstrap_rejected",
                entity_id=user_code,
                reason="Owner setup already completed",
                now=current,
            )
            session.commit()
            raise DuplicateBootstrapError("Owner setup has already been completed")

        owner_role = session.scalar(select(models.Role).where(models.Role.name == "Owner"))
        if owner_role is None:
            raise RuntimeError("Owner role is missing; apply the Stage 5 migration first")

        owner = models.User(
            user_code=user_code,
            name=name,
            password_hash=password_hash,
            role=owner_role,
            joining_date=joining_date,
            is_active=True,
            must_change_password=True,
        )
        session.add(owner)
        session.flush()

        recovery_key = secrets.token_urlsafe(32)
        session.add(
            models.RecoveryKey(
                key_hash=hash_secret(recovery_key),
                created_at=current,
            )
        )
        audit_service.log(
            session,
            user_id=owner.id,
            action="owner_bootstrapped",
            entity="users",
            entity_id=owner.user_code,
            new_value={"role": "Owner", "must_change_password": True},
            reason="Initial Owner setup",
            now=current,
        )
        session.commit()
        return BootstrapResult(user_id=owner.id, recovery_key=recovery_key)
    except DuplicateBootstrapError:
        raise
    except Exception:
        session.rollback()
        raise


def confirm_recovery_key(
    session: Session,
    recovery_key: str,
    *,
    now: datetime | None = None,
) -> bool:
    """Verify the one-time displayed key and record the Owner's saved-key confirmation."""
    current = _utc_now(now)
    begin_immediate(session)
    try:
        active_key = _active_recovery_key(session)
        _check_recovery_key_lock(
            session,
            active_key,
            action="recovery_key_confirmation_locked",
            entity_id=None,
            now=current,
        )
        valid = False
        if active_key is not None:
            try:
                valid = verify_secret(active_key.key_hash, recovery_key)
            except InvalidCredentialHashError:
                valid = False
        if not valid or active_key is None:
            _record_recovery_key_failure(
                session,
                active_key,
                action="recovery_key_confirmation_failed",
                entity_id=None,
                reason="Recovery key confirmation failed",
                now=current,
            )
            raise RecoveryKeyError("recovery key is invalid or no longer active")

        if active_key.confirmed_at is None:
            active_key.confirmed_at = current
        active_key.failed_attempts = 0
        active_key.locked_until = None
        audit_service.log(
            session,
            user_id=None,
            action="recovery_key_confirmed",
            entity="recovery_keys",
            entity_id=active_key.id,
            new_value={"confirmed_at": active_key.confirmed_at},
            reason="Owner confirmed the recovery key was saved",
            now=current,
        )
        session.commit()
        return True
    except (AccountLockedError, RecoveryKeyError):
        raise
    except Exception:
        session.rollback()
        raise


@lru_cache(maxsize=1)
def _dummy_password_hash() -> str:
    # A process-random secret avoids a user-enumeration timing shortcut without creating
    # a hardcoded or persisted credential.
    return hash_secret(secrets.token_urlsafe(32))


def login(
    session: Session,
    *,
    user_code: str,
    password: str,
    now: datetime | None = None,
) -> AuthSession:
    """Authenticate a user code and password and return an in-memory idle session."""
    current = _utc_now(now)
    begin_immediate(session)
    try:
        recovery_key = _active_recovery_key(session)
        if recovery_key is not None and recovery_key.confirmed_at is None:
            _audit_failure(
                session,
                user_id=None,
                action="login_setup_incomplete",
                entity_id=user_code,
                reason="Recovery key confirmation is required",
                now=current,
            )
            session.commit()
            raise RecoveryKeyNotConfirmedError(
                "confirm the displayed recovery key before using the Owner account"
            )

        user = session.scalar(
            select(models.User)
            .options(joinedload(models.User.role).joinedload(models.Role.permissions))
            .where(models.User.user_code == user_code)
        )
        if user is None:
            try:
                verify_secret(_dummy_password_hash(), password)
            except InvalidCredentialHashError:
                pass
            _audit_failure(
                session,
                user_id=None,
                action="login_failed",
                entity_id=user_code,
                reason="Invalid credentials",
                now=current,
            )
            session.commit()
            raise InvalidCredentialsError("invalid credentials")

        if user.locked_until is not None and user.locked_until > current:
            _audit_failure(
                session,
                user_id=user.id,
                action="login_locked",
                entity_id=user.user_code,
                reason="Login attempted while the account was locked",
                now=current,
            )
            session.commit()
            raise AccountLockedError(user.locked_until)

        if user.locked_until is not None:
            user.locked_until = None
            user.failed_attempts = 0

        if not user.is_active:
            _audit_failure(
                session,
                user_id=user.id,
                action="login_inactive",
                entity_id=user.user_code,
                reason="Inactive user login rejected",
                now=current,
            )
            session.commit()
            raise InvalidCredentialsError("invalid credentials")

        try:
            password_valid = verify_secret(user.password_hash, password)
        except InvalidCredentialHashError:
            password_valid = False

        if not password_valid:
            user.failed_attempts += 1
            if user.failed_attempts >= 5:
                user.locked_until = current + timedelta(minutes=5)
            _audit_failure(
                session,
                user_id=user.id,
                action="login_failed",
                entity_id=user.user_code,
                reason="Invalid credentials",
                now=current,
                new_value={
                    "failed_attempts": user.failed_attempts,
                    "locked_until": user.locked_until,
                },
            )
            session.commit()
            raise InvalidCredentialsError("invalid credentials")

        user.failed_attempts = 0
        user.locked_until = None
        audit_service.log(
            session,
            user_id=user.id,
            action="login_succeeded",
            entity="users",
            entity_id=user.user_code,
            new_value={"must_change_password": user.must_change_password},
            reason="Password login succeeded",
            now=current,
        )
        must_change_password = user.must_change_password
        user_id = user.id
        session.commit()
        return start_auth_session(
            user_id=user_id,
            idle_timeout=timedelta(minutes=settings.session_idle_timeout_minutes),
            must_change_password=must_change_password,
            now=current,
        )
    except (
        AccountLockedError,
        InvalidCredentialsError,
        RecoveryKeyNotConfirmedError,
    ):
        raise
    except Exception:
        session.rollback()
        raise


def validate_session(
    auth_session: AuthSession,
    *,
    now: datetime | None = None,
    touch: bool = True,
) -> None:
    auth_session.validate(now=now, touch=touch)


def change_password(
    session: Session,
    auth_session: AuthSession,
    *,
    current_password: str,
    new_password: str,
    now: datetime | None = None,
) -> None:
    current = _utc_now(now)
    password_hash = hash_password(new_password)
    begin_immediate(session)
    try:
        user = resolve_session_user(
            session,
            auth_session,
            now=current,
            allow_password_change=True,
            touch=False,
        )
        try:
            valid = verify_secret(user.password_hash, current_password)
        except InvalidCredentialHashError:
            valid = False
        if not valid:
            _audit_failure(
                session,
                user_id=user.id,
                action="password_change_failed",
                entity_id=user.user_code,
                reason="Current password verification failed",
                now=current,
            )
            session.commit()
            raise InvalidCredentialsError("current password is incorrect")

        user.password_hash = password_hash
        user.must_change_password = False
        user.failed_attempts = 0
        user.locked_until = None
        audit_service.log(
            session,
            user_id=user.id,
            action="password_changed",
            entity="users",
            entity_id=user.user_code,
            old_value={"must_change_password": auth_session.must_change_password},
            new_value={"must_change_password": False},
            reason="User changed password",
            now=current,
        )
        user_id = user.id
        session.commit()
        revoke_user_sessions(user_id, except_session=auth_session)
        auth_session.must_change_password = False
        auth_session.last_activity_at = current
        auth_session.user_id = user_id
    except InvalidCredentialsError:
        raise
    except Exception:
        session.rollback()
        raise


def _approval_user(session: Session, auth_session: AuthSession, current: datetime) -> models.User:
    user = resolve_session_user(session, auth_session, now=current, touch=True)
    if user.role.name not in {"Owner", "In-charge"}:
        raise AuthenticationError("approval PIN is available only to Owner and In-charge")
    return user


def set_pin(
    session: Session,
    auth_session: AuthSession,
    *,
    pin: str,
    now: datetime | None = None,
) -> None:
    current = _utc_now(now)
    pin_hash = hash_pin(pin)
    begin_immediate(session)
    try:
        user = _approval_user(session, auth_session, current)
        user.pin_hash = pin_hash
        user.pin_failed_attempts = 0
        user.pin_locked_until = None
        audit_service.log(
            session,
            user_id=user.id,
            action="approval_pin_set",
            entity="users",
            entity_id=user.user_code,
            new_value={"approval_pin_set": True},
            reason="Approval PIN set by its owner",
            now=current,
        )
        session.commit()
    except Exception:
        session.rollback()
        raise


def verify_pin(
    session: Session,
    auth_session: AuthSession,
    *,
    pin: str,
    now: datetime | None = None,
) -> bool:
    current = _utc_now(now)
    begin_immediate(session)
    try:
        user = _approval_user(session, auth_session, current)
        if user.pin_locked_until is not None and user.pin_locked_until > current:
            _audit_failure(
                session,
                user_id=user.id,
                action="approval_pin_locked",
                entity_id=user.user_code,
                reason="Approval PIN attempted while locked",
                now=current,
            )
            locked_until = user.pin_locked_until
            session.commit()
            raise AccountLockedError(locked_until)

        if user.pin_locked_until is not None:
            user.pin_locked_until = None
            user.pin_failed_attempts = 0

        try:
            valid = user.pin_hash is not None and verify_secret(user.pin_hash, pin)
        except InvalidCredentialHashError:
            valid = False
        if not valid:
            user.pin_failed_attempts += 1
            if user.pin_failed_attempts >= 5:
                user.pin_locked_until = current + timedelta(minutes=5)
            _audit_failure(
                session,
                user_id=user.id,
                action="approval_pin_failed",
                entity_id=user.user_code,
                reason="Invalid approval PIN",
                now=current,
                new_value={
                    "pin_failed_attempts": user.pin_failed_attempts,
                    "pin_locked_until": user.pin_locked_until,
                },
            )
            session.commit()
            raise InvalidCredentialsError("invalid approval PIN")

        user.pin_failed_attempts = 0
        user.pin_locked_until = None
        audit_service.log(
            session,
            user_id=user.id,
            action="approval_pin_verified",
            entity="users",
            entity_id=user.user_code,
            reason="Approval PIN verified",
            now=current,
        )
        session.commit()
        auth_session.last_activity_at = current
        return True
    except (AccountLockedError, InvalidCredentialsError):
        raise
    except Exception:
        session.rollback()
        raise


def reset_owner_password_with_recovery_key(
    session: Session,
    *,
    recovery_key: str,
    target_owner_user_id: int,
    new_password: str,
    now: datetime | None = None,
) -> str:
    """Reset one explicitly selected active Owner and rotate the installation key."""
    current = _utc_now(now)
    new_password_hash = hash_password(new_password)
    begin_immediate(session)
    try:
        active_key = _active_recovery_key(session)
        _check_recovery_key_lock(
            session,
            active_key,
            action="owner_recovery_locked",
            entity_id=target_owner_user_id,
            now=current,
        )
        valid = False
        if active_key is not None and active_key.confirmed_at is not None:
            try:
                valid = verify_secret(active_key.key_hash, recovery_key)
            except InvalidCredentialHashError:
                valid = False
        if active_key is None or not valid:
            _record_recovery_key_failure(
                session,
                active_key,
                action="owner_recovery_failed",
                entity_id=target_owner_user_id,
                reason="Recovery key verification failed",
                now=current,
            )
            raise RecoveryKeyError("recovery key is invalid or unavailable")

        owner = session.scalar(
            select(models.User)
            .join(models.Role)
            .where(
                models.User.id == target_owner_user_id,
                models.User.is_active.is_(True),
                models.Role.name == "Owner",
            )
        )
        if owner is None:
            audit_service.log(
                session,
                user_id=None,
                action="owner_recovery_target_rejected",
                entity="users",
                entity_id=target_owner_user_id,
                reason="Recovery target must be an active Owner",
                now=current,
            )
            session.commit()
            raise RecoveryKeyError("target must be an active Owner")

        old_must_change_password = owner.must_change_password
        active_key.used_at = current
        session.flush()
        replacement_key = secrets.token_urlsafe(32)
        session.add(
            models.RecoveryKey(
                key_hash=hash_secret(replacement_key),
                created_at=current,
            )
        )
        owner.password_hash = new_password_hash
        owner.must_change_password = True
        owner.failed_attempts = 0
        owner.locked_until = None
        audit_service.log(
            session,
            user_id=owner.id,
            action="owner_password_reset",
            entity="users",
            entity_id=owner.user_code,
            old_value={"must_change_password": old_must_change_password},
            new_value={
                "must_change_password": True,
                "recovery_key_rotated": True,
            },
            reason="Owner password reset with recovery key",
            now=current,
        )
        session.commit()
        revoke_user_sessions(owner.id)
        return replacement_key
    except (AccountLockedError, RecoveryKeyError):
        raise
    except Exception:
        session.rollback()
        raise


def logout(
    session: Session,
    auth_session: AuthSession,
    *,
    now: datetime | None = None,
) -> None:
    if auth_session.logged_out:
        return
    current = _utc_now(now)
    begin_immediate(session)
    try:
        user = session.get(models.User, auth_session.user_id)
        audit_service.log(
            session,
            user_id=user.id if user is not None else None,
            action="logout",
            entity="users",
            entity_id=user.user_code if user is not None else None,
            reason="User logged out",
            now=current,
        )
        session.commit()
        auth_session.logout()
    except Exception:
        session.rollback()
        raise
