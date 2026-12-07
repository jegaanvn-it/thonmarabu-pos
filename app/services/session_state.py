from __future__ import annotations

import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy.orm import Session, joinedload

from app import models


class SessionExpiredError(Exception):
    """Raised when a local authenticated session is logged out or idle-expired."""


class PasswordChangeRequiredError(Exception):
    """Raised when a first-login user attempts an operation before changing password."""


_ACTIVE_SESSIONS: dict[str, AuthSession] = {}


@dataclass(slots=True)
class AuthSession:
    session_id: str
    user_id: int
    created_at: datetime
    last_activity_at: datetime
    idle_timeout: timedelta
    must_change_password: bool
    logged_out: bool = False

    def validate(self, *, now: datetime | None = None, touch: bool = False) -> None:
        current = now or datetime.now(UTC)
        if current.tzinfo is None or current.utcoffset() is None:
            raise ValueError("session timestamps must be timezone-aware")
        current = current.astimezone(UTC)
        if (
            self.logged_out
            or _ACTIVE_SESSIONS.get(self.session_id) is not self
            or current < self.last_activity_at.astimezone(UTC)
        ):
            self.logged_out = True
            _ACTIVE_SESSIONS.pop(self.session_id, None)
            raise SessionExpiredError("session is no longer active")
        if current >= self.last_activity_at.astimezone(UTC) + self.idle_timeout:
            self.logged_out = True
            _ACTIVE_SESSIONS.pop(self.session_id, None)
            raise SessionExpiredError("session expired after inactivity")
        if touch:
            self.last_activity_at = current

    def logout(self) -> None:
        self.logged_out = True
        _ACTIVE_SESSIONS.pop(self.session_id, None)


def start_auth_session(
    *,
    user_id: int,
    now: datetime,
    idle_timeout: timedelta,
    must_change_password: bool,
) -> AuthSession:
    session = AuthSession(
        session_id=secrets.token_urlsafe(32),
        user_id=user_id,
        created_at=now,
        last_activity_at=now,
        idle_timeout=idle_timeout,
        must_change_password=must_change_password,
    )
    _ACTIVE_SESSIONS[session.session_id] = session
    return session


def revoke_user_sessions(
    user_id: int,
    *,
    except_session: AuthSession | None = None,
) -> None:
    for auth_session in tuple(_ACTIVE_SESSIONS.values()):
        if auth_session.user_id == user_id and auth_session is not except_session:
            auth_session.logout()


def resolve_session_user(
    session: Session,
    auth_session: AuthSession,
    *,
    now: datetime | None = None,
    allow_password_change: bool = False,
    touch: bool = True,
) -> models.User:
    auth_session.validate(now=now, touch=False)
    user = (
        session.query(models.User)
        .options(joinedload(models.User.role).joinedload(models.Role.permissions))
        .filter(models.User.id == auth_session.user_id)
        .one_or_none()
    )
    if user is None or not user.is_active:
        auth_session.logout()
        raise SessionExpiredError("session user is unavailable")
    auth_session.must_change_password = user.must_change_password
    if user.must_change_password and not allow_password_change:
        raise PasswordChangeRequiredError("password change is required before continuing")
    if touch:
        auth_session.validate(now=now, touch=True)
    return user
