from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    DDL,
    Boolean,
    CheckConstraint,
    Index,
    Integer,
    String,
    UniqueConstraint,
    event,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base
from app.database.utc_datetime import UTCDateTime

if TYPE_CHECKING:
    from app.models.product import Product


class Category(Base):
    __tablename__ = "categories"
    __table_args__ = (
        UniqueConstraint("name", name="uq_categories_name"),
        CheckConstraint("length(trim(name)) > 0", name="ck_categories_name_non_empty"),
        CheckConstraint("sort_order >= 0", name="ck_categories_sort_order_nonnegative"),
        Index("ix_categories_sort_order", "sort_order"),
        Index("ix_categories_is_active", "is_active"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    sort_order: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default=text("0"),
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        server_default=text("1"),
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

    products: Mapped[list[Product]] = relationship(
        back_populates="category",
        passive_deletes="all",
    )


event.listen(
    Category.__table__,
    "after_create",
    DDL(
        """
        CREATE TRIGGER IF NOT EXISTS categories_no_delete
        BEFORE DELETE ON categories
        FOR EACH ROW
        BEGIN
            SELECT RAISE(ABORT, 'categories cannot be deleted; set is_active to false');
        END;
        """
    ),
)
