from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    DDL,
    CheckConstraint,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    event,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base
from app.database.utc_datetime import UTCDateTime

if TYPE_CHECKING:
    from app.models.business_day import BusinessDay
    from app.models.user import User


class Shift(Base):
    __tablename__ = "shifts"
    __table_args__ = (
        CheckConstraint(
            "status IN ('open', 'closed')",
            name="ck_shifts_status",
        ),
        CheckConstraint(
            "(status = 'open' AND closed_at IS NULL AND closed_by_user_id IS NULL) OR "
            "(status = 'closed' AND closed_at IS NOT NULL AND closed_by_user_id IS NOT NULL)",
            name="ck_shifts_close_state",
        ),
    CheckConstraint(
        "opening_cash_paise IS NULL OR (typeof(opening_cash_paise) = 'integer' "
        "AND opening_cash_paise >= 0)",
        name="ck_shifts_opening_cash_paise",
    ),
    CheckConstraint(
        "counted_cash_paise IS NULL OR (typeof(counted_cash_paise) = 'integer' "
        "AND counted_cash_paise >= 0)",
        name="ck_shifts_counted_cash_paise",
    ),
    CheckConstraint(
        "expected_cash_paise IS NULL OR (typeof(expected_cash_paise) = 'integer' "
        "AND expected_cash_paise >= 0)",
        name="ck_shifts_expected_cash_paise",
    ),
    CheckConstraint(
        "cash_difference_paise IS NULL OR typeof(cash_difference_paise) = 'integer'",
        name="ck_shifts_cash_difference_integer",
    ),
    CheckConstraint(
        "expected_cash_paise IS NULL OR (typeof(expected_cash_paise) = 'integer' "
        "AND expected_cash_paise >= 0)",
        name="ck_shifts_expected_cash_paise",
    ),
    CheckConstraint(
        "cash_difference_paise IS NULL OR typeof(cash_difference_paise) = 'integer'",
        name="ck_shifts_cash_difference_integer",
    ),
    CheckConstraint("forced IN (0, 1)", name="ck_shifts_forced"),
        Index(
            "uq_shifts_one_open_per_user",
            "user_id",
            unique=True,
            sqlite_where=text("status = 'open'"),
        ),
        Index("ix_shifts_business_day_id", "business_day_id"),
        Index("ix_shifts_user_id", "user_id"),
        Index("ix_shifts_status", "status"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    business_day_id: Mapped[int] = mapped_column(
        ForeignKey("business_days.id", ondelete="RESTRICT"),
        nullable=False,
    )
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    opened_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    closed_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    closed_by_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=True,
    )
    close_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    opening_cash_paise: Mapped[int | None] = mapped_column(Integer, nullable=True)
    counted_cash_paise: Mapped[int | None] = mapped_column(Integer, nullable=True)
    expected_cash_paise: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cash_difference_paise: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cash_difference_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    forced: Mapped[bool] = mapped_column(
        nullable=False,
        default=False,
        server_default=text("0"),
    )
    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime(),
        nullable=False,
        default=lambda: datetime.now(UTC),
        server_default=func.current_timestamp(),
    )

    business_day: Mapped[BusinessDay] = relationship(back_populates="shifts")
    owner: Mapped[User] = relationship(foreign_keys=[user_id])
    closed_by: Mapped[User | None] = relationship(foreign_keys=[closed_by_user_id])


event.listen(
    Shift.__table__,
    "after_create",
    DDL(
        """
        CREATE TRIGGER shifts_opening_cash_required
        BEFORE INSERT ON shifts
        FOR EACH ROW
        WHEN NEW.opening_cash_paise IS NULL
        BEGIN
            SELECT RAISE(ABORT, 'opening cash is required for a new shift');
        END;
        """
    ),
)

event.listen(
    Shift.__table__,
    "after_create",
    DDL(
        """
        CREATE TRIGGER shifts_cash_close_evidence
        BEFORE UPDATE OF status ON shifts
        FOR EACH ROW WHEN OLD.status='open' AND NEW.status='closed' AND (
          NEW.expected_cash_paise IS NULL OR NEW.counted_cash_paise IS NULL
          OR NEW.cash_difference_paise IS NOT (NEW.counted_cash_paise - NEW.expected_cash_paise)
          OR (NEW.cash_difference_paise <> 0 AND length(trim(COALESCE(NEW.cash_difference_reason,''))) = 0)
        )
        BEGIN SELECT RAISE(ABORT, 'shift closure requires cash difference and explanation'); END
        """
    ),
)
event.listen(
    Shift.__table__,
    "after_create",
    DDL(
        """
        CREATE TRIGGER shifts_close_requires_no_active_bills
        BEFORE UPDATE OF status ON shifts
        FOR EACH ROW
        WHEN OLD.status='open' AND NEW.status='closed'
          AND EXISTS (
              SELECT 1 FROM bills AS b
              WHERE b.shift_id=OLD.id AND b.status IN ('draft', 'held')
                AND NOT EXISTS (SELECT 1 FROM invoices AS i WHERE i.bill_id=b.id)
          )
        BEGIN
            SELECT RAISE(ABORT, 'shift cannot close while draft or held bills remain');
        END;
        """
    ),
)
event.listen(
    Shift.__table__,
    "after_create",
    DDL(
        """
        CREATE TRIGGER shifts_close_requires_cash_and_force_evidence
        BEFORE UPDATE OF status ON shifts
        FOR EACH ROW
        WHEN OLD.status = 'open' AND NEW.status = 'closed'
          AND (
              NEW.counted_cash_paise IS NULL
              OR (NEW.closed_by_user_id = OLD.user_id AND NEW.forced <> 0)
              OR (
                  NEW.closed_by_user_id <> OLD.user_id
                  AND (
                      NEW.forced <> 1
                      OR length(trim(COALESCE(NEW.close_reason, ''))) = 0
                  )
              )
          )
        BEGIN
            SELECT RAISE(ABORT, 'shift closure requires counted cash and valid closure evidence');
        END;
        """
    ),
)
event.listen(
    Shift.__table__,
    "after_create",
    DDL(
        """
        CREATE TRIGGER shifts_open_requires_active_business_day
        BEFORE INSERT ON shifts
        FOR EACH ROW
        WHEN NOT EXISTS (
            SELECT 1 FROM business_days
            WHERE id = NEW.business_day_id AND status = 'open'
        )
        BEGIN
            SELECT RAISE(ABORT, 'a shift requires the active business day');
        END;
        """
    ),
)
event.listen(
    Shift.__table__,
    "after_create",
    DDL(
        """
        CREATE TRIGGER business_days_close_requires_no_open_shifts
        BEFORE UPDATE OF status ON business_days
        FOR EACH ROW
        WHEN OLD.status = 'open'
          AND NEW.status = 'closed'
          AND EXISTS (
              SELECT 1 FROM shifts
              WHERE business_day_id = OLD.id AND status = 'open'
          )
        BEGIN
            SELECT RAISE(ABORT, 'business day cannot close while shifts are open');
        END;
        """
    ),
)
event.listen(
    Shift.__table__,
    "after_create",
    DDL(
        """
        CREATE TRIGGER shifts_identity_immutable
        BEFORE UPDATE ON shifts
        FOR EACH ROW
        WHEN NEW.business_day_id IS NOT OLD.business_day_id
          OR NEW.user_id IS NOT OLD.user_id
          OR NEW.opened_at IS NOT OLD.opened_at
        BEGIN
            SELECT RAISE(ABORT, 'shift ownership and opening details are immutable');
        END;
        """
    ),
)
event.listen(
    Shift.__table__,
    "after_create",
    DDL(
        """
        CREATE TRIGGER shifts_no_delete
        BEFORE DELETE ON shifts
        FOR EACH ROW
        BEGIN
            SELECT RAISE(ABORT, 'shift history cannot be deleted');
        END;
        """
    ),
)
event.listen(
    Shift.__table__,
    "after_create",
    DDL(
        """
        CREATE TRIGGER shifts_closed_immutable
        BEFORE UPDATE ON shifts
        FOR EACH ROW
        WHEN OLD.status = 'closed'
        BEGIN
            SELECT RAISE(ABORT, 'closed shifts are immutable');
        END;
        """
    ),
)
event.listen(
    Shift.__table__,
    "after_create",
    DDL(
        """
        CREATE TRIGGER shifts_manager_close_requires_reason
        BEFORE UPDATE OF status ON shifts
        FOR EACH ROW
        WHEN OLD.status = 'open'
          AND NEW.status = 'closed'
          AND NEW.closed_by_user_id <> OLD.user_id
          AND length(trim(COALESCE(NEW.close_reason, ''))) = 0
        BEGIN
            SELECT RAISE(ABORT, 'a reason is required when closing another user shift');
        END;
        """
    ),
)
event.listen(
    Shift.__table__,
    "after_create",
    DDL(
        """
        CREATE TRIGGER shifts_status_transition
        BEFORE UPDATE OF status ON shifts
        FOR EACH ROW
        WHEN OLD.status <> NEW.status
          AND NOT (OLD.status = 'open' AND NEW.status = 'closed')
        BEGIN
            SELECT RAISE(ABORT, 'shift can only transition from open to closed');
        END;
        """
    ),
)
