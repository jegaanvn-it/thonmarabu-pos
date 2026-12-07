from __future__ import annotations

import inspect
from collections.abc import Callable
from functools import wraps
from typing import TYPE_CHECKING, Any, TypeVar

from sqlalchemy.orm import Session

from app.services.session_state import (
    AuthSession,
    PasswordChangeRequiredError,
    resolve_session_user,
)

if TYPE_CHECKING:
    from app.models.user import User

OWNER = "Owner"
IN_CHARGE = "In-charge"
CASHIER = "Cashier"

CREATE_BILLS = "billing.create"
VIEW_BILL_HISTORY = "billing.history.view"
REPRINT_BILL = "billing.reprint"
APPLY_DISCOUNT = "discount.apply"
REQUEST_CANCELLATION = "cancellation.request"
APPROVE_CANCELLATION = "cancellation.approve"
RECORD_REFUND = "refund.record"
MANAGE_CATALOG = "catalog.manage"
VIEW_CATALOG = "catalog.view"
CHANGE_DISH_PRICE = "catalog.price.change"
TOGGLE_AVAILABILITY = "catalog.availability.toggle"
MANAGE_USERS = "users.manage"
VIEW_SALES_REPORTS = "reports.view_all"
VIEW_OWN_SHIFT_SUMMARY = "reports.view_own_shift"
MANAGE_OWN_SHIFT = "shift.manage_own"
CLOSE_ABANDONED_SHIFT = "shift.close_abandoned"
CLOSE_OTHER_SHIFT = "shift.close_other"
APPROVE_SHIFT_ADJUSTMENT = "shift_adjustment.approve"
ACCESS_OTHER_HELD_BILL = "held_bill.access_other"
FINALIZE_DAY = "day.finalize"
OPEN_BUSINESS_DAY = "day.open"
REOPEN_DAY = "day.reopen"
VIEW_ALL_AUDIT = "audit.view_all"
VIEW_SELECTED_AUDIT = "audit.view_selected"
MANAGE_SETTINGS = "settings.manage"
RUN_BACKUP = "backup.run_manual"
RESTORE_BACKUP = "backup.restore"

SRS_ROLE_PERMISSIONS: dict[str, frozenset[str]] = {
    OWNER: frozenset(
        {
            CREATE_BILLS,
            VIEW_BILL_HISTORY,
            REPRINT_BILL,
            APPLY_DISCOUNT,
            REQUEST_CANCELLATION,
            APPROVE_CANCELLATION,
            RECORD_REFUND,
            MANAGE_CATALOG,
            VIEW_CATALOG,
            CHANGE_DISH_PRICE,
            TOGGLE_AVAILABILITY,
            MANAGE_USERS,
            VIEW_SALES_REPORTS,
            VIEW_OWN_SHIFT_SUMMARY,
            MANAGE_OWN_SHIFT,
            CLOSE_ABANDONED_SHIFT,
            CLOSE_OTHER_SHIFT,
            APPROVE_SHIFT_ADJUSTMENT,
            ACCESS_OTHER_HELD_BILL,
            FINALIZE_DAY,
            OPEN_BUSINESS_DAY,
            REOPEN_DAY,
            VIEW_ALL_AUDIT,
            VIEW_SELECTED_AUDIT,
            MANAGE_SETTINGS,
            RUN_BACKUP,
            RESTORE_BACKUP,
        }
    ),
    IN_CHARGE: frozenset(
        {
            CREATE_BILLS,
            VIEW_BILL_HISTORY,
            REPRINT_BILL,
            APPLY_DISCOUNT,
            REQUEST_CANCELLATION,
            APPROVE_CANCELLATION,
            RECORD_REFUND,
            TOGGLE_AVAILABILITY,
            VIEW_CATALOG,
            VIEW_SALES_REPORTS,
            VIEW_OWN_SHIFT_SUMMARY,
            MANAGE_OWN_SHIFT,
            CLOSE_ABANDONED_SHIFT,
            CLOSE_OTHER_SHIFT,
            APPROVE_SHIFT_ADJUSTMENT,
            ACCESS_OTHER_HELD_BILL,
            FINALIZE_DAY,
            VIEW_SELECTED_AUDIT,
        }
    ),
    CASHIER: frozenset(
        {
            CREATE_BILLS,
            VIEW_BILL_HISTORY,
            REPRINT_BILL,
            APPLY_DISCOUNT,
            REQUEST_CANCELLATION,
            VIEW_CATALOG,
            VIEW_OWN_SHIFT_SUMMARY,
            MANAGE_OWN_SHIFT,
        }
    ),
}

ALL_PERMISSION_CODES = frozenset().union(*SRS_ROLE_PERMISSIONS.values())


class AuthorizationError(Exception):
    """Raised when a caller lacks a required service permission."""


F = TypeVar("F", bound=Callable[..., Any])


def has_permission(user: User, permission_code: str) -> bool:
    if not user.is_active or user.must_change_password or user.role is None:
        return False
    return any(
        permission.permission_code == permission_code
        for permission in user.role.permissions
    )


def require_permission(permission_code: str) -> Callable[[F], F]:
    """Authorize a service function using its ``actor`` and optional ``session`` args."""

    def decorate(function: F) -> F:
        signature = inspect.signature(function)

        @wraps(function)
        def wrapped(*args: Any, **kwargs: Any):
            bound = signature.bind(*args, **kwargs)
            actor = bound.arguments.get("actor")
            database_session = bound.arguments.get("session")
            if isinstance(actor, AuthSession):
                if not isinstance(database_session, Session):
                    raise AuthorizationError("an active database session is required")
                try:
                    actor = resolve_session_user(database_session, actor)
                except PasswordChangeRequiredError as error:
                    raise AuthorizationError(str(error)) from error
                bound.arguments["actor"] = actor
            if actor is None or not has_permission(actor, permission_code):
                raise AuthorizationError(f"permission required: {permission_code}")
            return function(*bound.args, **bound.kwargs)

        return wrapped  # type: ignore[return-value]

    return decorate
