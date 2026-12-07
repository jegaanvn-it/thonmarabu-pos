from __future__ import annotations

from datetime import UTC, date, datetime
from typing import TYPE_CHECKING

from argon2 import Type, extract_parameters
from argon2.exceptions import InvalidHashError
from sqlalchemy import (
    DDL,
    Boolean,
    CheckConstraint,
    Date,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    event,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship, synonym, validates

from app.database.base import Base
from app.database.utc_datetime import UTCDateTime

if TYPE_CHECKING:
    from app.models.audit_log import AuditLog
    from app.models.product_price_history import ProductPriceHistory
    from app.models.role import Role


class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        UniqueConstraint("user_code", name="uq_users_user_code"),
        CheckConstraint("length(trim(user_code)) > 0", name="ck_users_user_code_non_empty"),
        CheckConstraint("length(trim(name)) > 0", name="ck_users_name_non_empty"),
        CheckConstraint(
            "substr(password_hash, 1, 10) = '$argon2id$'",
            name="ck_users_password_hash_argon2id",
        ),
        CheckConstraint(
            "approval_pin_hash IS NULL OR substr(approval_pin_hash, 1, 10) = '$argon2id$'",
            name="ck_users_approval_pin_hash_argon2id",
        ),
        CheckConstraint(
            "failed_login_attempts >= 0",
            name="ck_users_failed_login_attempts_nonnegative",
        ),
        CheckConstraint(
            "approval_pin_failed_attempts >= 0",
            name="ck_users_approval_pin_failed_attempts_nonnegative",
        ),
        CheckConstraint(
            "approval_pin_hash IS NOT NULL OR "
            "(approval_pin_failed_attempts = 0 AND approval_pin_locked_until IS NULL)",
            name="ck_users_pin_lock_state_requires_hash",
        ),
        Index("ix_users_role_id", "role_id"),
        Index("ix_users_is_active", "is_active"),
        Index("ix_users_locked_until", "locked_until"),
        Index("ix_users_approval_pin_locked_until", "approval_pin_locked_until"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_code: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    approval_pin_hash: Mapped[str | None] = mapped_column(String(255), nullable=True)
    role_id: Mapped[int] = mapped_column(
        ForeignKey("roles.id", ondelete="RESTRICT"),
        nullable=False,
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        server_default=text("1"),
    )
    must_change_password: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        server_default=text("1"),
    )
    failed_login_attempts: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default=text("0"),
    )
    locked_until: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    approval_pin_failed_attempts: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default=text("0"),
    )
    approval_pin_locked_until: Mapped[datetime | None] = mapped_column(
        UTCDateTime(),
        nullable=True,
    )
    joining_date: Mapped[date] = mapped_column(
        Date,
        nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime(),
        nullable=False,
        default=lambda: datetime.now(UTC),
        server_default=func.current_timestamp(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime(),
        nullable=False,
        default=lambda: datetime.now(UTC),
        onupdate=lambda: datetime.now(UTC),
        server_default=func.current_timestamp(),
    )

    role: Mapped[Role] = relationship(back_populates="users")
    pin_hash = synonym("approval_pin_hash")
    failed_attempts = synonym("failed_login_attempts")
    pin_failed_attempts = synonym("approval_pin_failed_attempts")
    pin_locked_until = synonym("approval_pin_locked_until")
    price_changes: Mapped[list[ProductPriceHistory]] = relationship(
        back_populates="changed_by_user",
        passive_deletes="all",
    )
    audit_logs: Mapped[list[AuditLog]] = relationship(
        back_populates="user",
        passive_deletes="all",
    )

    @validates("password_hash", "approval_pin_hash")
    def validate_argon2id_hash(self, key: str, value: str | None) -> str | None:
        if value is None:
            if key == "password_hash":
                raise ValueError("password_hash must be a valid Argon2id PHC hash")
            return None

        try:
            parameters = extract_parameters(value)
        except (InvalidHashError, TypeError, ValueError) as error:
            raise ValueError(f"{key} must be a valid Argon2id PHC hash") from error

        if parameters.type is not Type.ID:
            raise ValueError(f"{key} must be a valid Argon2id PHC hash")
        return value


event.listen(
    User.__table__,
    "after_create",
    DDL(
        """
        CREATE TRIGGER users_keep_one_active_owner
        BEFORE UPDATE OF is_active, role_id ON users
        FOR EACH ROW
        WHEN OLD.is_active = 1
          AND EXISTS (
              SELECT 1 FROM roles WHERE id = OLD.role_id AND name = 'Owner'
          )
          AND NOT (
              NEW.is_active = 1
              AND EXISTS (
                  SELECT 1 FROM roles WHERE id = NEW.role_id AND name = 'Owner'
              )
          )
          AND NOT EXISTS (
              SELECT 1
              FROM users AS remaining
              JOIN roles AS remaining_role ON remaining_role.id = remaining.role_id
              WHERE remaining.id <> OLD.id
                AND remaining.is_active = 1
                AND remaining_role.name = 'Owner'
          )
        BEGIN
            SELECT RAISE(ABORT, 'cannot remove the last active Owner');
        END;
        """
    ),
)
event.listen(
    User.__table__,
    "after_create",
    DDL(
        """
        CREATE TRIGGER prevent_users_delete
        BEFORE DELETE ON users
        BEGIN
            SELECT RAISE(ABORT, 'users cannot be deleted; set is_active to false');
        END;
        """
    ),
)
