"""Add immutable draft receipt print attempts and Tamil item snapshots.

Revision ID: 8ef0c1a9b2d3
Revises: c52a8d14f7e6
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "8ef0c1a9b2d3"
down_revision: str | Sequence[str] | None = "c52a8d14f7e6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _create_bill_item_guard(*, include_tamil_snapshot: bool) -> None:
    tamil_clause = (
        "OR NEW.product_name_ta_snapshot IS NOT OLD.product_name_ta_snapshot\n          "
        if include_tamil_snapshot
        else ""
    )
    op.execute("DROP TRIGGER IF EXISTS bill_items_update_guard")
    op.execute(
        f"""
        CREATE TRIGGER bill_items_update_guard
        BEFORE UPDATE ON bill_items
        FOR EACH ROW
        WHEN NEW.bill_id IS NOT OLD.bill_id
          OR NEW.line_number IS NOT OLD.line_number
          OR NEW.product_id IS NOT OLD.product_id
          OR NEW.product_code_snapshot IS NOT OLD.product_code_snapshot
          OR NEW.product_name_snapshot IS NOT OLD.product_name_snapshot
          {tamil_clause}OR NEW.created_at IS NOT OLD.created_at
          OR NOT (
              (
                  EXISTS (
                      SELECT 1 FROM bills WHERE id=NEW.bill_id AND status='draft'
                  )
                  AND NEW.unit_price_paise IS OLD.unit_price_paise
              )
              OR (
                  EXISTS (
                      SELECT 1 FROM bills WHERE id=NEW.bill_id AND status='held'
                  )
                  AND NEW.unit_price_paise IS NOT OLD.unit_price_paise
                  AND NEW.quantity IS OLD.quantity
                  AND NEW.line_total_paise = NEW.quantity * NEW.unit_price_paise
              )
          )
          OR NEW.quantity > COALESCE(
              (SELECT max_quantity_per_line FROM billing_settings WHERE id=1), 99
          )
        BEGIN
            SELECT RAISE(ABORT, 'bill item update requires draft edit or held repricing');
        END;
        """
    )


def upgrade() -> None:
    op.add_column(
        "bill_items",
        sa.Column("product_name_ta_snapshot", sa.String(length=120), nullable=True),
    )
    _create_bill_item_guard(include_tamil_snapshot=True)

    op.create_table(
        "bill_print_attempts",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("bill_id", sa.Integer(), nullable=False),
        sa.Column("actor_user_id", sa.Integer(), nullable=False),
        sa.Column("attempt_number", sa.Integer(), nullable=False),
        sa.Column("bill_version", sa.Integer(), nullable=False),
        sa.Column("is_reprint", sa.Boolean(), server_default=sa.text("0"), nullable=False),
        sa.Column("printer_name", sa.String(length=256), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.CheckConstraint("attempt_number > 0", name="ck_bill_print_attempt_number_positive"),
        sa.CheckConstraint("bill_version > 0", name="ck_bill_print_attempt_version_positive"),
        sa.CheckConstraint(
            "(attempt_number = 1 AND is_reprint = 0) OR "
            "(attempt_number > 1 AND is_reprint = 1)",
            name="ck_bill_print_attempt_reprint_consistent",
        ),
        sa.CheckConstraint("length(trim(printer_name)) > 0", name="ck_bill_print_printer_nonempty"),
        sa.ForeignKeyConstraint(["actor_user_id"], ["users.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["bill_id"], ["bills.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("bill_id", "attempt_number", name="uq_bill_print_attempt_number"),
    )
    op.create_index("ix_bill_print_attempts_created_at", "bill_print_attempts", ["created_at"])
    op.create_index("ix_bill_print_attempts_actor_user_id", "bill_print_attempts", ["actor_user_id"])
    op.execute(
        """
        CREATE TRIGGER bill_print_attempts_no_update
        BEFORE UPDATE ON bill_print_attempts
        FOR EACH ROW BEGIN
            SELECT RAISE(ABORT, 'bill print attempts are append-only');
        END;
        """
    )
    op.execute(
        """
        CREATE TRIGGER bill_print_attempts_no_delete
        BEFORE DELETE ON bill_print_attempts
        FOR EACH ROW BEGIN
            SELECT RAISE(ABORT, 'bill print attempts are append-only');
        END;
        """
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS bill_print_attempts_no_delete")
    op.execute("DROP TRIGGER IF EXISTS bill_print_attempts_no_update")
    op.drop_index("ix_bill_print_attempts_actor_user_id", table_name="bill_print_attempts")
    op.drop_index("ix_bill_print_attempts_created_at", table_name="bill_print_attempts")
    op.drop_table("bill_print_attempts")
    op.execute("DROP TRIGGER IF EXISTS bill_items_update_guard")
    op.drop_column("bill_items", "product_name_ta_snapshot")
    _create_bill_item_guard(include_tamil_snapshot=False)
