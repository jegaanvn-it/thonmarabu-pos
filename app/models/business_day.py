from __future__ import annotations

from datetime import UTC, date, datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    DDL,
    CheckConstraint,
    Date,
    ForeignKey,
    Index,
    String,
    event,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base
from app.database.utc_datetime import UTCDateTime

if TYPE_CHECKING:
    from app.models.shift import Shift
    from app.models.user import User


class BusinessDay(Base):
    __tablename__ = "business_days"
    __table_args__ = (
        CheckConstraint(
            "status IN ('open', 'closed')",
            name="ck_business_days_status",
        ),
        CheckConstraint(
            "(status = 'open' AND closed_at IS NULL AND closed_by_user_id IS NULL) OR "
            "(status = 'closed' AND closed_at IS NOT NULL AND closed_by_user_id IS NOT NULL)",
            name="ck_business_days_close_state",
        ),
        Index(
            "uq_business_days_one_open",
            "status",
            unique=True,
            sqlite_where=text("status = 'open'"),
        ),
        Index("uq_business_days_business_date", "business_date", unique=True),
        Index("ix_business_days_status", "status"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    business_date: Mapped[date] = mapped_column(Date, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    opened_by_user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    opened_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    closed_by_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=True,
    )
    closed_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime(),
        nullable=False,
        default=lambda: datetime.now(UTC),
        server_default=func.current_timestamp(),
    )

    opened_by: Mapped[User] = relationship(foreign_keys=[opened_by_user_id])
    closed_by: Mapped[User | None] = relationship(foreign_keys=[closed_by_user_id])
    shifts: Mapped[list[Shift]] = relationship(
        back_populates="business_day",
        passive_deletes="all",
    )


event.listen(
    BusinessDay.__table__,
    "after_create",
    DDL(
        """
        CREATE TRIGGER business_days_no_delete
        BEFORE DELETE ON business_days
        FOR EACH ROW
        BEGIN
            SELECT RAISE(ABORT, 'business-day history cannot be deleted');
        END;
        """
    ),
)
event.listen(
    BusinessDay.__table__,
    "after_create",
    DDL(
        """
        CREATE TRIGGER business_days_opening_fields_immutable
        BEFORE UPDATE ON business_days
        FOR EACH ROW
        WHEN NEW.business_date IS NOT OLD.business_date
          OR NEW.opened_by_user_id IS NOT OLD.opened_by_user_id
          OR NEW.opened_at IS NOT OLD.opened_at
        BEGIN
            SELECT RAISE(ABORT, 'business-day opening details are immutable');
        END;
        """
    ),
)
event.listen(
    BusinessDay.__table__,
    "after_create",
    DDL(
        """
        CREATE TRIGGER business_days_closed_immutable
        BEFORE UPDATE ON business_days
        FOR EACH ROW
        WHEN OLD.status = 'closed'
        BEGIN
            SELECT RAISE(ABORT, 'closed business days are immutable');
        END;
        """
    ),
)
event.listen(
    BusinessDay.__table__,
    "after_create",
    DDL(
        """
        CREATE TRIGGER business_days_status_transition
        BEFORE UPDATE OF status ON business_days
        FOR EACH ROW
        WHEN OLD.status <> NEW.status
          AND NOT (OLD.status = 'open' AND NEW.status = 'closed')
        BEGIN
            SELECT RAISE(ABORT, 'business day can only transition from open to closed');
        END;
        """
    ),
)
