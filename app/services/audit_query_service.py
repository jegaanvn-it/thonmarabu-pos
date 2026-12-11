from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta, timezone

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, joinedload

from app import models
from app.services import audit_service, financial_integrity_service
from app.services.permissions import (
    VIEW_ALL_AUDIT,
    VIEW_SELECTED_AUDIT,
    AuthorizationError,
    has_permission,
)

IST = timezone(timedelta(hours=5, minutes=30), name="Asia/Kolkata")
_IN_CHARGE_OPERATIONAL_ENTITIES = (
    "bills",
    "billing_settings",
    "business_days",
    "cancellation_requests",
    "categories",
    "discount_policies",
    "invoices",
    "payments",
    "products",
    "refunds",
    "shifts",
)


@dataclass(frozen=True, slots=True)
class AuditLogEntry:
    id: int
    created_at: datetime
    actor_name: str
    actor_code: str
    action: str
    entity: str
    entity_id: str | None
    reason: str | None
    old_value: str | None
    new_value: str | None


@dataclass(frozen=True, slots=True)
class IntegrityStatus:
    audit_row_count: int
    audit_chain_ok: bool
    audit_failure_row_id: int | None
    financial_row_count: int
    financial_chain_ok: bool
    financial_failure_row_id: int | None
    financial_failure_reason: str | None


def _current_actor(session: Session, actor: models.User) -> tuple[models.User, bool]:
    current = session.scalar(
        select(models.User)
        .options(joinedload(models.User.role).joinedload(models.Role.permissions))
        .where(models.User.id == actor.id)
    )
    if current is None:
        raise AuthorizationError("active user authentication is required")
    view_all = has_permission(current, VIEW_ALL_AUDIT)
    view_selected = has_permission(current, VIEW_SELECTED_AUDIT)
    if not view_all and not view_selected:
        raise AuthorizationError(f"permission required: {VIEW_ALL_AUDIT} or {VIEW_SELECTED_AUDIT}")
    return current, view_all


def _utc_bounds(
    start_date: date | None, end_date: date | None
) -> tuple[datetime | None, datetime | None]:
    if start_date is not None and isinstance(start_date, datetime):
        raise TypeError("audit filters must be calendar dates")
    if end_date is not None and isinstance(end_date, datetime):
        raise TypeError("audit filters must be calendar dates")
    if start_date is not None and end_date is not None and start_date > end_date:
        raise ValueError("audit start date must not follow end date")
    start = (
        datetime.combine(start_date, time.min, tzinfo=IST).astimezone(UTC)
        if start_date is not None
        else None
    )
    end = (
        datetime.combine(end_date + timedelta(days=1), time.min, tzinfo=IST).astimezone(UTC)
        if end_date is not None
        else None
    )
    return start, end


def list_audit_logs(
    session: Session,
    *,
    actor: models.User,
    start_date: date | None = None,
    end_date: date | None = None,
    entity: str | None = None,
    query: str | None = None,
    limit: int = 250,
) -> list[AuditLogEntry]:
    """Return audit records filtered by date, entity, search text, and caller permission."""
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 1000:
        raise ValueError("audit log limit must be between 1 and 1000")
    current_actor, view_all = _current_actor(session, actor)
    start, end = _utc_bounds(start_date, end_date)
    statement = select(models.AuditLog).options(joinedload(models.AuditLog.user))
    if not view_all:
        statement = statement.where(
            or_(
                models.AuditLog.entity.in_(_IN_CHARGE_OPERATIONAL_ENTITIES),
                (models.AuditLog.entity == "users") & (models.AuditLog.user_id == current_actor.id),
            )
        )
    if start is not None:
        statement = statement.where(models.AuditLog.created_at >= start)
    if end is not None:
        statement = statement.where(models.AuditLog.created_at < end)
    normalized_entity = entity.strip() if isinstance(entity, str) else ""
    if normalized_entity and normalized_entity != "all":
        statement = statement.where(models.AuditLog.entity == normalized_entity)
    rows = session.scalars(statement.order_by(models.AuditLog.id.desc())).all()
    search = query.strip().casefold() if isinstance(query, str) else ""
    entries: list[AuditLogEntry] = []
    for row in rows:
        actor_name = row.user.name if row.user is not None else "System"
        actor_code = row.user.user_code if row.user is not None else "—"
        if search:
            haystack = " ".join(
                part
                for part in (
                    actor_name,
                    actor_code,
                    row.action,
                    row.entity,
                    row.entity_id or "",
                    row.reason or "",
                    row.old_value or "",
                    row.new_value or "",
                )
            ).casefold()
            if search not in haystack:
                continue
        entries.append(
            AuditLogEntry(
                id=row.id,
                created_at=row.created_at,
                actor_name=actor_name,
                actor_code=actor_code,
                action=row.action,
                entity=row.entity,
                entity_id=row.entity_id,
                reason=row.reason,
                old_value=row.old_value,
                new_value=row.new_value,
            )
        )
        if len(entries) >= limit:
            break
    return entries


def list_audit_entities(session: Session, *, actor: models.User) -> list[str]:
    """Return distinct audit entity names visible to the signed-in caller."""
    current_actor, view_all = _current_actor(session, actor)
    statement = select(models.AuditLog.entity).distinct()
    if not view_all:
        statement = statement.where(
            or_(
                models.AuditLog.entity.in_(_IN_CHARGE_OPERATIONAL_ENTITIES),
                (models.AuditLog.entity == "users") & (models.AuditLog.user_id == current_actor.id),
            )
        )
    return sorted(str(name) for name in session.scalars(statement).all())


def get_integrity_status(session: Session, *, actor: models.User) -> IntegrityStatus:
    """Verify both the audit log chain and the financial integrity chain."""
    _current_actor(session, actor)
    audit_count = int(session.scalar(select(func.count()).select_from(models.AuditLog)) or 0)
    audit_failure = audit_service.verify_chain(session)
    financial_count = int(
        session.scalar(select(func.count()).select_from(models.FinancialChainEntry)) or 0
    )
    financial_failure = financial_integrity_service.verify_chain(session)
    return IntegrityStatus(
        audit_row_count=audit_count,
        audit_chain_ok=audit_failure is None,
        audit_failure_row_id=audit_failure.id if audit_failure is not None else None,
        financial_row_count=financial_count,
        financial_chain_ok=financial_failure is None,
        financial_failure_row_id=financial_failure.row_id if financial_failure is not None else None,
        financial_failure_reason=financial_failure.reason if financial_failure is not None else None,
    )
