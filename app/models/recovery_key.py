from __future__ import annotations

from datetime import UTC, datetime

from argon2 import Type, extract_parameters
from argon2.exceptions import InvalidHashError
from sqlalchemy import CheckConstraint, Index, Integer, String, func, text
from sqlalchemy.orm import Mapped, mapped_column, validates

from app.database.base import Base
from app.database.utc_datetime import UTCDateTime


class RecoveryKey(Base):
    __tablename__ = "recovery_keys"
    __table_args__ = (
        CheckConstraint(
            "substr(key_hash, 1, 10) = '$argon2id$'",
            name="ck_recovery_keys_hash_argon2id",
        ),
        CheckConstraint(
            "failed_attempts >= 0",
            name="ck_recovery_keys_failed_attempts_nonnegative",
        ),
        Index(
            "uq_recovery_keys_one_unused",
            "used_at",
            unique=True,
            sqlite_where=text("used_at IS NULL"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    key_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    failed_attempts: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default=text("0"),
    )
    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime(),
        nullable=False,
        default=lambda: datetime.now(UTC),
        server_default=func.current_timestamp(),
    )
    used_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    confirmed_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    locked_until: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)

    @validates("key_hash")
    def validate_argon2id_key_hash(self, _key: str, value: str) -> str:
        try:
            parameters = extract_parameters(value)
        except (InvalidHashError, TypeError, ValueError) as error:
            raise ValueError("key_hash must be a valid Argon2id PHC hash") from error
        if parameters.type is not Type.ID:
            raise ValueError("key_hash must be a valid Argon2id PHC hash")
        return value
