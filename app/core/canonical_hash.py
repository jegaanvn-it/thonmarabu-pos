from __future__ import annotations

import hashlib
import json
from datetime import UTC, date, datetime
from typing import Any

CANONICAL_HASH_VERSION = "canonical-json-v1"


def _normalize(value: Any) -> Any:
    if isinstance(value, datetime):
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("canonical timestamps must be timezone-aware")
        return value.astimezone(UTC).isoformat(timespec="microseconds").replace("+00:00", "Z")
    if isinstance(value, date):
        return value.isoformat()
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, (list, tuple)):
        return [_normalize(item) for item in value]
    if isinstance(value, dict):
        if any(not isinstance(key, str) for key in value):
            raise TypeError("canonical JSON object keys must be strings")
        return {key: _normalize(item) for key, item in value.items()}
    raise TypeError(f"unsupported canonical JSON type: {type(value).__name__}")


def canonical_json(value: Any) -> str:
    """Serialize supported values deterministically; binary floats are rejected."""
    return json.dumps(
        _normalize(value),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )


def canonical_hash(value: Any, *, hash_version: str = CANONICAL_HASH_VERSION) -> str:
    if not hash_version or not isinstance(hash_version, str):
        raise ValueError("hash version is required")
    envelope = {"hash_version": hash_version, "payload": value}
    return hashlib.sha256(canonical_json(envelope).encode("utf-8")).hexdigest()
