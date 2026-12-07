"""Add active-bill close guards and held-bill repricing support.

Revision ID: c52a8d14f7e6
Revises: f7a21c4d9e80
"""

from collections.abc import Sequence

from alembic import op

revision: str = "c52a8d14f7e6"
down_revision: str | Sequence[str] | None = "f7a21c4d9e80"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS bill_items_update_guard")
    op.execute(
        """
        CREATE TRIGGER bill_items_update_guard
        BEFORE UPDATE ON bill_items
        FOR EACH ROW
        WHEN NEW.bill_id IS NOT OLD.bill_id
          OR NEW.line_number IS NOT OLD.line_number
          OR NEW.product_id IS NOT OLD.product_id
          OR NEW.product_code_snapshot IS NOT OLD.product_code_snapshot
          OR NEW.product_name_snapshot IS NOT OLD.product_name_snapshot
          OR NEW.created_at IS NOT OLD.created_at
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

    op.execute(
        "DROP TRIGGER IF EXISTS business_days_close_requires_no_open_shifts_or_held_bills"
    )
    op.execute(
        """
        CREATE TRIGGER business_days_close_requires_no_open_shifts_or_held_bills
        BEFORE UPDATE OF status ON business_days
        FOR EACH ROW
        WHEN OLD.status='open' AND NEW.status='closed' AND (
            EXISTS (SELECT 1 FROM shifts WHERE business_day_id=OLD.id AND status='open')
            OR EXISTS (
                SELECT 1 FROM bills
                WHERE business_day_id=OLD.id AND status IN ('draft', 'held')
            )
        )
        BEGIN
            SELECT RAISE(ABORT, 'business day cannot close while shifts or active bills remain');
        END;
        """
    )
    op.execute(
        """
        CREATE TRIGGER shifts_close_requires_no_active_bills
        BEFORE UPDATE OF status ON shifts
        FOR EACH ROW
        WHEN OLD.status='open' AND NEW.status='closed'
          AND EXISTS (
              SELECT 1 FROM bills
              WHERE shift_id=OLD.id AND status IN ('draft', 'held')
          )
        BEGIN
            SELECT RAISE(ABORT, 'shift cannot close while draft or held bills remain');
        END;
        """
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS shifts_close_requires_no_active_bills")
    op.execute(
        "DROP TRIGGER IF EXISTS business_days_close_requires_no_open_shifts_or_held_bills"
    )
    op.execute(
        """
        CREATE TRIGGER business_days_close_requires_no_open_shifts_or_held_bills
        BEFORE UPDATE OF status ON business_days
        FOR EACH ROW
        WHEN OLD.status='open' AND NEW.status='closed' AND (
            EXISTS (SELECT 1 FROM shifts WHERE business_day_id=OLD.id AND status='open')
            OR EXISTS (SELECT 1 FROM bills WHERE business_day_id=OLD.id AND status='held')
        )
        BEGIN
            SELECT RAISE(ABORT, 'business day cannot close while shifts or held bills remain');
        END;
        """
    )
    op.execute("DROP TRIGGER IF EXISTS bill_items_update_guard")
    op.execute(
        """
        CREATE TRIGGER bill_items_update_guard
        BEFORE UPDATE ON bill_items
        FOR EACH ROW
        WHEN NEW.bill_id IS NOT OLD.bill_id
          OR NEW.line_number IS NOT OLD.line_number
          OR NEW.product_id IS NOT OLD.product_id
          OR NEW.product_code_snapshot IS NOT OLD.product_code_snapshot
          OR NEW.product_name_snapshot IS NOT OLD.product_name_snapshot
          OR NEW.unit_price_paise IS NOT OLD.unit_price_paise
          OR NEW.created_at IS NOT OLD.created_at
          OR NOT EXISTS (SELECT 1 FROM bills WHERE id=NEW.bill_id AND status='draft')
          OR NEW.quantity > COALESCE(
              (SELECT max_quantity_per_line FROM billing_settings WHERE id=1), 99
          )
        BEGIN
            SELECT RAISE(ABORT, 'bill item update requires a draft and valid quantity');
        END;
        """
    )
