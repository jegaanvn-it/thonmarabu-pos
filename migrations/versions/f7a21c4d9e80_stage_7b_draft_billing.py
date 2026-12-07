"""Add mutable draft/held billing foundation.

Revision ID: f7a21c4d9e80
Revises: d4f8b12c6a90
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "f7a21c4d9e80"
down_revision: str | Sequence[str] | None = "d4f8b12c6a90"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "billing_settings",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "max_quantity_per_line",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("99"),
        ),
        sa.Column("updated_by_user_id", sa.Integer(), nullable=True),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.current_timestamp(),
        ),
        sa.CheckConstraint("id = 1", name="ck_billing_settings_singleton"),
        sa.CheckConstraint(
            "typeof(max_quantity_per_line) = 'integer' AND max_quantity_per_line > 0",
            name="ck_billing_settings_max_quantity_positive",
        ),
        sa.ForeignKeyConstraint(
            ["updated_by_user_id"],
            ["users.id"],
            name="fk_billing_settings_updated_by_user_id_users",
            ondelete="RESTRICT",
        ),
    )
    op.create_index(
        "ix_billing_settings_updated_by_user_id",
        "billing_settings",
        ["updated_by_user_id"],
    )
    op.execute(
        "INSERT INTO billing_settings (id, max_quantity_per_line) VALUES (1, 99)"
    )

    op.create_table(
        "discount_policies",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("role_id", sa.Integer(), nullable=False),
        sa.Column("max_discount_basis_points", sa.Integer(), nullable=True),
        sa.Column("updated_by_user_id", sa.Integer(), nullable=True),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.current_timestamp(),
        ),
        sa.UniqueConstraint("role_id", name="uq_discount_policies_role_id"),
        sa.CheckConstraint(
            "max_discount_basis_points IS NULL OR "
            "(typeof(max_discount_basis_points) = 'integer' "
            "AND max_discount_basis_points BETWEEN 0 AND 10000)",
            name="ck_discount_policies_limit_basis_points",
        ),
        sa.ForeignKeyConstraint(
            ["role_id"],
            ["roles.id"],
            name="fk_discount_policies_role_id_roles",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["updated_by_user_id"],
            ["users.id"],
            name="fk_discount_policies_updated_by_user_id_users",
            ondelete="RESTRICT",
        ),
    )
    op.create_index(
        "ix_discount_policies_updated_by_user_id",
        "discount_policies",
        ["updated_by_user_id"],
    )
    op.execute(
        """
        INSERT INTO discount_policies (role_id, max_discount_basis_points)
        SELECT id, CASE name WHEN 'Cashier' THEN 500 WHEN 'In-charge' THEN 1000 END
        FROM roles WHERE name IN ('Cashier', 'In-charge')
        """
    )
    op.execute(
        "INSERT INTO discount_policies (role_id, max_discount_basis_points) "
        "SELECT id, NULL FROM roles WHERE name='Owner'"
    )
    seeded_count = op.get_bind().scalar(
        sa.text("SELECT count(*) FROM discount_policies")
    )
    if seeded_count != 3:
        raise RuntimeError(
            "Stage 7B requires the seeded Owner, In-charge, and Cashier roles"
        )

    op.create_table(
        "bills",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("bill_uuid", sa.String(length=36), nullable=False),
        sa.Column("client_request_uuid", sa.String(length=36), nullable=False),
        sa.Column("request_fingerprint", sa.String(length=64), nullable=False),
        sa.Column("request_hash_version", sa.String(length=32), nullable=False),
        sa.Column("created_by_user_id", sa.Integer(), nullable=False),
        sa.Column("current_operator_user_id", sa.Integer(), nullable=True),
        sa.Column("business_day_id", sa.Integer(), nullable=False),
        sa.Column("shift_id", sa.Integer(), nullable=False),
        sa.Column("bill_type", sa.String(length=16), nullable=False),
        sa.Column(
            "status",
            sa.String(length=16),
            nullable=False,
            server_default=sa.text("'draft'"),
        ),
        sa.Column("version", sa.Integer(), nullable=False, server_default=sa.text("1")),
        sa.Column("subtotal_paise", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("discount_paise", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("final_total_paise", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("discount_input_type", sa.String(length=16), nullable=True),
        sa.Column("discount_input_value", sa.Integer(), nullable=True),
        sa.Column("discount_reason", sa.Text(), nullable=True),
        sa.Column("discount_actor_user_id", sa.Integer(), nullable=True),
        sa.Column("discount_approver_user_id", sa.Integer(), nullable=True),
        sa.Column("discount_approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.current_timestamp(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.current_timestamp(),
        ),
        sa.Column("discarded_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("bill_uuid", name="uq_bills_bill_uuid"),
        sa.UniqueConstraint("client_request_uuid", name="uq_bills_client_request_uuid"),
        sa.CheckConstraint("length(bill_uuid) = 36", name="ck_bills_uuid_length"),
        sa.CheckConstraint(
            "length(client_request_uuid) = 36",
            name="ck_bills_client_request_uuid_length",
        ),
        sa.CheckConstraint(
            "length(request_fingerprint) = 64",
            name="ck_bills_request_fingerprint_length",
        ),
        sa.CheckConstraint("bill_type IN ('counter', 'takeaway')", name="ck_bills_bill_type"),
        sa.CheckConstraint("status IN ('draft', 'held', 'discarded')", name="ck_bills_status"),
        sa.CheckConstraint(
            "(status = 'discarded' AND discarded_at IS NOT NULL) OR "
            "(status <> 'discarded' AND discarded_at IS NULL)",
            name="ck_bills_discarded_timestamp_consistent",
        ),
        sa.CheckConstraint("version >= 1", name="ck_bills_version_positive"),
        sa.CheckConstraint(
            "typeof(subtotal_paise) = 'integer' AND subtotal_paise >= 0",
            name="ck_bills_subtotal_integer_nonnegative",
        ),
        sa.CheckConstraint(
            "typeof(discount_paise) = 'integer' AND discount_paise >= 0 "
            "AND discount_paise <= subtotal_paise",
            name="ck_bills_discount_within_subtotal",
        ),
        sa.CheckConstraint(
            "typeof(final_total_paise) = 'integer' "
            "AND final_total_paise = subtotal_paise - discount_paise "
            "AND final_total_paise >= 0",
            name="ck_bills_total_consistent",
        ),
        sa.CheckConstraint(
            "(discount_input_type IS NULL AND discount_input_value IS NULL "
            "AND discount_reason IS NULL AND discount_actor_user_id IS NULL "
            "AND discount_approver_user_id IS NULL AND discount_approved_at IS NULL) "
            "OR (discount_input_type IS NOT NULL AND discount_input_type IN ('percentage', 'fixed') "
            "AND typeof(discount_input_value) = 'integer' AND discount_input_value > 0 "
            "AND discount_reason IS NOT NULL AND length(trim(discount_reason)) > 0 "
            "AND discount_actor_user_id IS NOT NULL "
            "AND ((discount_approver_user_id IS NULL AND discount_approved_at IS NULL) "
            "OR (discount_approver_user_id IS NOT NULL AND discount_approved_at IS NOT NULL)))",
            name="ck_bills_discount_state_consistent",
        ),
        sa.ForeignKeyConstraint(
            ["created_by_user_id"], ["users.id"],
            name="fk_bills_created_by_user_id_users", ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["current_operator_user_id"], ["users.id"],
            name="fk_bills_current_operator_user_id_users", ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["business_day_id"], ["business_days.id"],
            name="fk_bills_business_day_id_business_days", ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["shift_id"], ["shifts.id"],
            name="fk_bills_shift_id_shifts", ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["discount_actor_user_id"], ["users.id"],
            name="fk_bills_discount_actor_user_id_users", ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["discount_approver_user_id"], ["users.id"],
            name="fk_bills_discount_approver_user_id_users", ondelete="RESTRICT"
        ),
    )
    op.create_index("ix_bills_creator_status", "bills", ["created_by_user_id", "status"])
    op.create_index("ix_bills_business_day_status", "bills", ["business_day_id", "status"])
    op.create_index("ix_bills_shift_id", "bills", ["shift_id"])
    op.create_index("ix_bills_created_at", "bills", ["created_at"])

    op.create_table(
        "bill_items",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("bill_id", sa.Integer(), nullable=False),
        sa.Column("line_number", sa.Integer(), nullable=False),
        sa.Column("product_id", sa.Integer(), nullable=False),
        sa.Column("product_code_snapshot", sa.String(length=32), nullable=False),
        sa.Column("product_name_snapshot", sa.String(length=120), nullable=False),
        sa.Column("unit_price_paise", sa.Integer(), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("line_total_paise", sa.Integer(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.current_timestamp(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.current_timestamp(),
        ),
        sa.UniqueConstraint("bill_id", "line_number", name="uq_bill_items_bill_line"),
        sa.CheckConstraint("line_number > 0", name="ck_bill_items_line_number_positive"),
        sa.CheckConstraint(
            "typeof(quantity) = 'integer' AND quantity > 0",
            name="ck_bill_items_quantity_positive_integer",
        ),
        sa.CheckConstraint(
            "typeof(unit_price_paise) = 'integer' AND unit_price_paise >= 0",
            name="ck_bill_items_unit_price_nonnegative",
        ),
        sa.CheckConstraint(
            "typeof(line_total_paise) = 'integer' AND line_total_paise >= 0 "
            "AND line_total_paise = quantity * unit_price_paise",
            name="ck_bill_items_line_total_consistent",
        ),
        sa.CheckConstraint(
            "length(trim(product_code_snapshot)) > 0",
            name="ck_bill_items_product_code_snapshot_nonempty",
        ),
        sa.CheckConstraint(
            "length(trim(product_name_snapshot)) > 0",
            name="ck_bill_items_product_name_snapshot_nonempty",
        ),
        sa.ForeignKeyConstraint(
            ["bill_id"], ["bills.id"],
            name="fk_bill_items_bill_id_bills", ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["product_id"], ["products.id"],
            name="fk_bill_items_product_id_products", ondelete="RESTRICT"
        ),
    )
    op.create_index("ix_bill_items_product_id", "bill_items", ["product_id"])

    op.create_table(
        "bill_events",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("bill_id", sa.Integer(), nullable=False),
        sa.Column("event_sequence", sa.Integer(), nullable=False),
        sa.Column("bill_version", sa.Integer(), nullable=False),
        sa.Column("event_type", sa.String(length=40), nullable=False),
        sa.Column("actor_user_id", sa.Integer(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("event_data", sa.Text(), nullable=False),
        sa.Column("hash_version", sa.String(length=32), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.current_timestamp(),
        ),
        sa.UniqueConstraint("bill_id", "event_sequence", name="uq_bill_events_sequence"),
        sa.CheckConstraint("event_sequence > 0", name="ck_bill_events_sequence_positive"),
        sa.CheckConstraint("length(trim(event_type)) > 0", name="ck_bill_events_event_type_nonempty"),
        sa.CheckConstraint("length(hash_version) > 0", name="ck_bill_events_hash_version_nonempty"),
        sa.ForeignKeyConstraint(
            ["bill_id"], ["bills.id"],
            name="fk_bill_events_bill_id_bills", ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["actor_user_id"], ["users.id"],
            name="fk_bill_events_actor_user_id_users", ondelete="RESTRICT"
        ),
    )
    op.create_index(
        "ix_bill_events_bill_created",
        "bill_events",
        ["bill_id", "created_at"],
    )
    op.create_index("ix_bill_events_actor_user_id", "bill_events", ["actor_user_id"])

    _create_triggers()


def downgrade() -> None:
    for trigger_name in (
        "discount_policies_role_defaults_insert",
        "discount_policies_role_defaults_update",
        "business_days_close_requires_no_open_shifts_or_held_bills",
        "bill_items_insert_guard",
        "bill_items_update_guard",
        "bill_items_delete_guard",
        "bills_context_valid_on_insert",
        "bills_context_immutable",
        "bills_status_transition",
        "bills_discarded_immutable",
        "bills_no_delete",
        "bill_events_no_update",
        "bill_events_no_delete",
    ):
        op.execute(f"DROP TRIGGER IF EXISTS {trigger_name}")

    op.drop_table("bill_events")
    op.drop_table("bill_items")
    op.drop_table("bills")
    op.drop_table("discount_policies")
    op.drop_table("billing_settings")


def _create_triggers() -> None:
    op.execute(
        """
        CREATE TRIGGER discount_policies_role_defaults_insert
        BEFORE INSERT ON discount_policies
        FOR EACH ROW
        WHEN ((SELECT name FROM roles WHERE id=NEW.role_id)='Owner'
              AND NEW.max_discount_basis_points IS NOT NULL)
          OR ((SELECT name FROM roles WHERE id=NEW.role_id)<>'Owner'
              AND NEW.max_discount_basis_points IS NULL)
        BEGIN
            SELECT RAISE(ABORT, 'Owner discount policy must be unrestricted; other roles require a limit');
        END;
        """
    )
    op.execute(
        """
        CREATE TRIGGER discount_policies_role_defaults_update
        BEFORE UPDATE OF role_id, max_discount_basis_points ON discount_policies
        FOR EACH ROW
        WHEN ((SELECT name FROM roles WHERE id=NEW.role_id)='Owner'
              AND NEW.max_discount_basis_points IS NOT NULL)
          OR ((SELECT name FROM roles WHERE id=NEW.role_id)<>'Owner'
              AND NEW.max_discount_basis_points IS NULL)
        BEGIN
            SELECT RAISE(ABORT, 'Owner discount policy must be unrestricted; other roles require a limit');
        END;
        """
    )
    op.execute(
        """
        CREATE TRIGGER bills_context_valid_on_insert
        BEFORE INSERT ON bills
        FOR EACH ROW
        WHEN NOT EXISTS (
            SELECT 1 FROM business_days AS d
            JOIN shifts AS s ON s.business_day_id=d.id
            WHERE d.id=NEW.business_day_id AND d.status='open'
              AND s.id=NEW.shift_id AND s.status='open'
              AND s.user_id=NEW.created_by_user_id
          ) OR NEW.status <> 'draft'
        BEGIN
            SELECT RAISE(ABORT, 'bill requires creator open shift on active business day');
        END;
        """
    )
    op.execute(
        """
        CREATE TRIGGER bills_context_immutable
        BEFORE UPDATE ON bills
        FOR EACH ROW
        WHEN NEW.bill_uuid IS NOT OLD.bill_uuid
          OR NEW.client_request_uuid IS NOT OLD.client_request_uuid
          OR NEW.request_fingerprint IS NOT OLD.request_fingerprint
          OR NEW.request_hash_version IS NOT OLD.request_hash_version
          OR NEW.created_by_user_id IS NOT OLD.created_by_user_id
          OR NEW.business_day_id IS NOT OLD.business_day_id
          OR NEW.shift_id IS NOT OLD.shift_id
          OR NEW.bill_type IS NOT OLD.bill_type
          OR NEW.created_at IS NOT OLD.created_at
        BEGIN
            SELECT RAISE(ABORT, 'bill identity and creation context are immutable');
        END;
        """
    )
    op.execute(
        """
        CREATE TRIGGER bills_status_transition
        BEFORE UPDATE OF status ON bills
        FOR EACH ROW
        WHEN OLD.status <> NEW.status AND NOT (
            (OLD.status='draft' AND NEW.status IN ('held', 'discarded'))
            OR (OLD.status='held' AND NEW.status IN ('draft', 'discarded'))
        )
        BEGIN
            SELECT RAISE(ABORT, 'invalid bill status transition');
        END;
        """
    )
    op.execute(
        """
        CREATE TRIGGER bills_discarded_immutable
        BEFORE UPDATE ON bills
        FOR EACH ROW WHEN OLD.status='discarded'
        BEGIN
            SELECT RAISE(ABORT, 'discarded bills are immutable');
        END;
        """
    )
    op.execute(
        """
        CREATE TRIGGER bills_no_delete
        BEFORE DELETE ON bills
        FOR EACH ROW BEGIN
            SELECT RAISE(ABORT, 'bills cannot be deleted; discard the draft');
        END;
        """
    )
    op.execute(
        """
        CREATE TRIGGER bill_items_insert_guard
        BEFORE INSERT ON bill_items
        FOR EACH ROW
        WHEN NOT EXISTS (SELECT 1 FROM bills WHERE id=NEW.bill_id AND status='draft')
          OR NOT EXISTS (
              SELECT 1 FROM products AS p JOIN categories AS c ON c.id=p.category_id
              WHERE p.id=NEW.product_id AND p.is_active=1 AND p.is_available=1 AND c.is_active=1
          )
          OR NEW.quantity > COALESCE(
              (SELECT max_quantity_per_line FROM billing_settings WHERE id=1), 99
          )
        BEGIN
            SELECT RAISE(ABORT, 'bill item requires a draft, available product and valid quantity');
        END;
        """
    )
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
    op.execute(
        """
        CREATE TRIGGER bill_items_delete_guard
        BEFORE DELETE ON bill_items
        FOR EACH ROW
        WHEN NOT EXISTS (SELECT 1 FROM bills WHERE id=OLD.bill_id AND status='draft')
        BEGIN
            SELECT RAISE(ABORT, 'bill items can only be removed from a draft');
        END;
        """
    )
    op.execute(
        """
        CREATE TRIGGER bill_events_no_update
        BEFORE UPDATE ON bill_events
        FOR EACH ROW BEGIN
            SELECT RAISE(ABORT, 'bill events are append-only');
        END;
        """
    )
    op.execute(
        """
        CREATE TRIGGER bill_events_no_delete
        BEFORE DELETE ON bill_events
        FOR EACH ROW BEGIN
            SELECT RAISE(ABORT, 'bill events are append-only');
        END;
        """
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
