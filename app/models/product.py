from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    DDL,
    Boolean,
    CheckConstraint,
    ForeignKey,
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
    from app.models.category import Category
    from app.models.product_price_history import ProductPriceHistory


class Product(Base):
    __tablename__ = "products"
    __table_args__ = (
        UniqueConstraint("product_code", name="uq_products_product_code"),
        CheckConstraint(
            "length(trim(product_code)) > 0",
            name="ck_products_product_code_non_empty",
        ),
        CheckConstraint("length(trim(name_en)) > 0", name="ck_products_name_en_non_empty"),
        CheckConstraint(
            "food_type IN ('veg', 'non-veg')",
            name="ck_products_food_type",
        ),
        CheckConstraint(
            "typeof(current_price_paise) = 'integer' AND current_price_paise >= 0",
            name="ck_products_price_integer_nonnegative",
        ),
        Index("ix_products_category_id", "category_id"),
        Index("ix_products_is_active", "is_active"),
        Index("ix_products_is_available", "is_available"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    product_code: Mapped[str] = mapped_column(String(32), nullable=False)
    name_en: Mapped[str] = mapped_column(String(120), nullable=False)
    name_ta: Mapped[str | None] = mapped_column(String(120), nullable=True)
    category_id: Mapped[int] = mapped_column(
        ForeignKey("categories.id", ondelete="RESTRICT"),
        nullable=False,
    )
    description: Mapped[str | None] = mapped_column(String(500), nullable=True)
    food_type: Mapped[str] = mapped_column(String(16), nullable=False)
    current_price_paise: Mapped[int] = mapped_column(Integer, nullable=False)
    is_available: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        server_default=text("1"),
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        server_default=text("1"),
    )
    image_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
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

    category: Mapped[Category] = relationship(back_populates="products")
    price_history: Mapped[list[ProductPriceHistory]] = relationship(
        back_populates="product",
        passive_deletes="all",
    )


event.listen(
    Product.__table__,
    "after_create",
    DDL(
        """
        CREATE TRIGGER products_product_code_immutable
        BEFORE UPDATE OF product_code ON products
        FOR EACH ROW
        WHEN NEW.product_code <> OLD.product_code
        BEGIN
            SELECT RAISE(ABORT, 'product_code cannot be changed');
        END;
        """
    ),
)
event.listen(
    Product.__table__,
    "after_create",
    DDL(
        """
        CREATE TRIGGER products_no_delete
        BEFORE DELETE ON products
        FOR EACH ROW
        BEGIN
            SELECT RAISE(ABORT, 'products cannot be deleted; set is_active to false');
        END;
        """
    ),
)
