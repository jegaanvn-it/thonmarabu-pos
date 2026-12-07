from __future__ import annotations

import hashlib
import json
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import AuditLog
from app.models.audit_log import GENESIS_HASH
from app.services.service_transactions import begin_immediate

_REDACTED = "[REDACTED]"
_SENSITIVE_KEY_PARTS = ("password", "pin", "recovery", "secret", "token")


def _sanitize(value: Any) -> Any:
    if isinstance(value, dict):
        sanitized: dict[str, Any] = {}
        for key, item in value.items():
            key_text = str(key)
            if any(fragment in key_text.casefold() for fragment in _SENSITIVE_KEY_PARTS):
                sanitized[key_text] = _REDACTED
            else:
                sanitized[key_text] = _sanitize(item)
        return sanitized
    if isinstance(value, (list, tuple)):
        return [_sanitize(item) for item in value]
    return value


def _json_default(value: Any) -> str:
    if isinstance(value, datetime):
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("audit datetimes must be timezone-aware")
        return value.astimezone(UTC).isoformat(timespec="microseconds").replace("+00:00", "Z")
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    raise TypeError(f"unsupported audit value type: {type(value).__name__}")


def canonical_json(value: Any) -> str:
    return json.dumps(
        _sanitize(value),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
        default=_json_default,
    )


def _utc_timestamp(value: datetime | None) -> datetime:
    timestamp = value or datetime.now(UTC)
    if timestamp.tzinfo is None or timestamp.utcoffset() is None:
        raise ValueError("audit timestamps must be timezone-aware")
    return timestamp.astimezone(UTC)


def _timestamp_text(value: datetime) -> str:
    return value.astimezone(UTC).isoformat(timespec="microseconds").replace("+00:00", "Z")


def _row_hash(
    *,
    previous_hash: str,
    row_id: int,
    user_id: int | None,
    action: str,
    entity: str,
    entity_id: str | None,
    old_value: str | None,
    new_value: str | None,
    reason: str | None,
    created_at: datetime,
) -> str:
    canonical = canonical_json(
        {
            "id": row_id,
            "user_id": user_id,
            "action": action,
            "entity": entity,
            "entity_id": entity_id,
            "old_value": old_value,
            "new_value": new_value,
            "reason": reason,
            "created_at": _timestamp_text(created_at),
        }
    )
    return hashlib.sha256((previous_hash + canonical).encode("utf-8")).hexdigest()


def log(
    session: Session,
    *,
    user_id: int | None,
    action: str,
    entity: str,
    entity_id: str | int | None = None,
    old_value: Any = None,
    new_value: Any = None,
    reason: str | None = None,
    now: datetime | None = None,
) -> AuditLog:
    """Append and hash an audit row; joins the caller's transaction when present."""
    if not action.strip() or not entity.strip():
        raise ValueError("audit action and entity are required")
    owns_transaction = not session.in_transaction()
    try:
        begin_immediate(session)
        previous = session.scalar(select(AuditLog).order_by(AuditLog.id.desc()).limit(1))
        previous_hash = previous.row_hash if previous is not None else GENESIS_HASH
        row_id = previous.id + 1 if previous is not None else 1
        created_at = _utc_timestamp(now)
        old_json = None if old_value is None else canonical_json(old_value)
        new_json = None if new_value is None else canonical_json(new_value)
        normalized_entity_id = None if entity_id is None else str(entity_id)
        row_hash = _row_hash(
            previous_hash=previous_hash,
            row_id=row_id,
            user_id=user_id,
            action=action,
            entity=entity,
            entity_id=normalized_entity_id,
            old_value=old_json,
            new_value=new_json,
            reason=reason,
            created_at=created_at,
        )
        row = AuditLog(
            id=row_id,
            user_id=user_id,
            action=action,
            entity=entity,
            entity_id=normalized_entity_id,
            old_value=old_json,
            new_value=new_json,
            reason=reason,
            created_at=created_at,
            prev_hash=previous_hash,
            row_hash=row_hash,
        )
        session.add(row)
        session.flush()
        if owns_transaction:
            session.commit()
        return row
    except Exception:
        if owns_transaction:
            session.rollback()
        raise


def verify_chain(session: Session) -> AuditLog | None:
    """Return the first row whose payload hash or previous-hash link is invalid."""
    expected_previous = GENESIS_HASH
    rows = session.scalars(select(AuditLog).order_by(AuditLog.id)).all()
    for row in rows:
        if row.prev_hash != expected_previous:
            return row
        expected_hash = _row_hash(
            previous_hash=row.prev_hash,
            row_id=row.id,
            user_id=row.user_id,
            action=row.action,
            entity=row.entity,
            entity_id=row.entity_id,
            old_value=row.old_value,
            new_value=row.new_value,
            reason=row.reason,
            created_at=row.created_at,
        )
        if row.row_hash != expected_hash:
            return row
        expected_previous = row.row_hash
    return None
