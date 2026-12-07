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
    event,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base
from app.database.utc_datetime import UTCDateTime

if TYPE_CHECKING:
    from app.models.product import Product
    from app.models.user import User


class ProductPriceHistory(Base):
    __tablename__ = "price_history"
    __table_args__ = (
        CheckConstraint(
            "typeof(old_price_paise) = 'integer' AND old_price_paise >= 0",
            name="ck_price_history_old_price_integer_nonnegative",
        ),
        CheckConstraint(
            "typeof(new_price_paise) = 'integer' AND new_price_paise >= 0",
            name="ck_price_history_new_price_integer_nonnegative",
        ),
        CheckConstraint("length(trim(reason)) > 0", name="ck_price_history_reason_non_empty"),
        Index("ix_price_history_product_id", "product_id"),
        Index("ix_price_history_changed_by", "changed_by"),
        Index("ix_price_history_effective_from", "effective_from"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    product_id: Mapped[int] = mapped_column(
        ForeignKey("products.id", ondelete="RESTRICT"),
        nullable=False,
    )
    old_price_paise: Mapped[int] = mapped_column(Integer, nullable=False)
    new_price_paise: Mapped[int] = mapped_column(Integer, nullable=False)
    changed_by: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    reason: Mapped[str] = mapped_column(String(500), nullable=False)
    effective_from: Mapped[datetime] = mapped_column(
        UTCDateTime(),
        nullable=False,
        default=lambda: datetime.now(UTC),
        server_default=func.current_timestamp(),
    )

    product: Mapped[Product] = relationship(back_populates="price_history")
    changed_by_user: Mapped[User] = relationship(back_populates="price_changes")


event.listen(
    ProductPriceHistory.__table__,
    "after_create",
    DDL(
        """
        CREATE TRIGGER price_history_no_update
        BEFORE UPDATE ON price_history
        FOR EACH ROW
        BEGIN
            SELECT RAISE(ABORT, 'price history is append-only');
        END;
        """
    ),
)
event.listen(
    ProductPriceHistory.__table__,
    "after_create",
    DDL(
        """
        CREATE TRIGGER price_history_no_delete
        BEFORE DELETE ON price_history
        FOR EACH ROW
        BEGIN
            SELECT RAISE(ABORT, 'price history cannot be deleted');
        END;
        """
    ),
)
