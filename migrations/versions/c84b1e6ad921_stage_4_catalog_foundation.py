"""Stage 4 categories, products, and price history foundation.

Revision ID: c84b1e6ad921
Revises: a91d3f4c6e20
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c84b1e6ad921"
down_revision: str | Sequence[str] | None = "a91d3f4c6e20"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "categories",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("sort_order", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("1"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.CheckConstraint("length(trim(name)) > 0", name="ck_categories_name_non_empty"),
        sa.CheckConstraint("sort_order >= 0", name="ck_categories_sort_order_nonnegative"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("name", name="uq_categories_name"),
    )
    op.create_index("ix_categories_sort_order", "categories", ["sort_order"])
    op.create_index("ix_categories_is_active", "categories", ["is_active"])

    op.create_table(
        "products",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("product_code", sa.String(length=32), nullable=False),
        sa.Column("name_en", sa.String(length=120), nullable=False),
        sa.Column("name_ta", sa.String(length=120), nullable=True),
        sa.Column("category_id", sa.Integer(), nullable=False),
        sa.Column("description", sa.String(length=500), nullable=True),
        sa.Column("food_type", sa.String(length=16), nullable=False),
        sa.Column("current_price_paise", sa.Integer(), nullable=False),
        sa.Column("is_available", sa.Boolean(), server_default=sa.text("1"), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("1"), nullable=False),
        sa.Column("image_path", sa.String(length=500), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "length(trim(product_code)) > 0",
            name="ck_products_product_code_non_empty",
        ),
        sa.CheckConstraint("length(trim(name_en)) > 0", name="ck_products_name_en_non_empty"),
        sa.CheckConstraint(
            "food_type IN ('veg', 'non-veg')",
            name="ck_products_food_type",
        ),
        sa.CheckConstraint(
            "typeof(current_price_paise) = 'integer' AND current_price_paise >= 0",
            name="ck_products_price_integer_nonnegative",
        ),
        sa.ForeignKeyConstraint(["category_id"], ["categories.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("product_code", name="uq_products_product_code"),
    )
    op.create_index("ix_products_category_id", "products", ["category_id"])
    op.create_index("ix_products_is_active", "products", ["is_active"])
    op.create_index("ix_products_is_available", "products", ["is_available"])

    op.create_table(
        "price_history",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("product_id", sa.Integer(), nullable=False),
        sa.Column("old_price_paise", sa.Integer(), nullable=False),
        sa.Column("new_price_paise", sa.Integer(), nullable=False),
        sa.Column("changed_by", sa.Integer(), nullable=False),
        sa.Column("reason", sa.String(length=500), nullable=False),
        sa.Column(
            "effective_from",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "typeof(old_price_paise) = 'integer' AND old_price_paise >= 0",
            name="ck_price_history_old_price_integer_nonnegative",
        ),
        sa.CheckConstraint(
            "typeof(new_price_paise) = 'integer' AND new_price_paise >= 0",
            name="ck_price_history_new_price_integer_nonnegative",
        ),
        sa.CheckConstraint(
            "length(trim(reason)) > 0",
            name="ck_price_history_reason_non_empty",
        ),
        sa.ForeignKeyConstraint(["product_id"], ["products.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["changed_by"], ["users.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_price_history_product_id", "price_history", ["product_id"])
    op.create_index("ix_price_history_changed_by", "price_history", ["changed_by"])
    op.create_index("ix_price_history_effective_from", "price_history", ["effective_from"])

    op.execute(
        """
        CREATE TRIGGER products_product_code_immutable
        BEFORE UPDATE OF product_code ON products
        FOR EACH ROW
        WHEN NEW.product_code <> OLD.product_code
        BEGIN
            SELECT RAISE(ABORT, 'product_code cannot be changed');
        END;
        """
    )
    op.execute(
        """
        CREATE TRIGGER products_no_delete
        BEFORE DELETE ON products
        FOR EACH ROW
        BEGIN
            SELECT RAISE(ABORT, 'products cannot be deleted; set is_active to false');
        END;
        """
    )
    op.execute(
        """
        CREATE TRIGGER price_history_no_update
        BEFORE UPDATE ON price_history
        FOR EACH ROW
        BEGIN
            SELECT RAISE(ABORT, 'price history is append-only');
        END;
        """
    )
    op.execute(
        """
        CREATE TRIGGER price_history_no_delete
        BEFORE DELETE ON price_history
        FOR EACH ROW
        BEGIN
            SELECT RAISE(ABORT, 'price history cannot be deleted');
        END;
        """
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS price_history_no_update")
    op.execute("DROP TRIGGER IF EXISTS price_history_no_delete")
    op.execute("DROP TRIGGER IF EXISTS products_product_code_immutable")
    op.execute("DROP TRIGGER IF EXISTS products_no_delete")
    op.drop_table("price_history")
    op.drop_table("products")
    op.drop_table("categories")
