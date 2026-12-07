"""Add immutable sales, payments, refunds, cancellations and integrity records.

Revision ID: e6b18a9d72c4
Revises: 8ef0c1a9b2d3
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "e6b18a9d72c4"
down_revision: str | Sequence[str] | None = "8ef0c1a9b2d3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

GENESIS = "0" * 64


def _append_chain(connection, entity_type: str, entity_id: str, payload: dict) -> None:
    previous = connection.execute(
        sa.text("SELECT row_hash FROM financial_chain ORDER BY id DESC LIMIT 1")
    ).scalar_one_or_none() or GENESIS
    payload_json = json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    )
    row_hash = hashlib.sha256((previous + payload_json).encode("utf-8")).hexdigest()
    connection.execute(
        sa.text(
            "INSERT INTO financial_chain "
            "(entity_type, entity_id, payload_json, hash_version, prev_hash, row_hash, created_at) "
            "VALUES (:type, :id, :payload, 'canonical-json-v1', :prev, :hash, CURRENT_TIMESTAMP)"
        ),
        {"type": entity_type, "id": entity_id, "payload": payload_json, "prev": previous, "hash": row_hash},
    )


def upgrade() -> None:
    op.add_column("bills", sa.Column("finalized_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("shifts", sa.Column("expected_cash_paise", sa.Integer(), nullable=True))
    op.add_column("shifts", sa.Column("cash_difference_paise", sa.Integer(), nullable=True))
    op.add_column("shifts", sa.Column("cash_difference_reason", sa.Text(), nullable=True))

    op.create_table(
        "receipt_settings",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("reference_prefix", sa.String(12), nullable=False, server_default="TM"),
        sa.Column("updated_by_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.CheckConstraint("id = 1", name="ck_receipt_settings_singleton"),
        sa.CheckConstraint("length(trim(reference_prefix)) BETWEEN 1 AND 12", name="ck_receipt_settings_prefix"),
    )
    op.create_index("ix_receipt_settings_updated_by", "receipt_settings", ["updated_by_user_id"])
    op.execute("INSERT INTO receipt_settings (id, reference_prefix) VALUES (1, 'TM')")

    op.create_table(
        "invoice_counters",
        sa.Column("financial_year", sa.String(5), primary_key=True),
        sa.Column("next_number", sa.Integer(), nullable=False),
        sa.CheckConstraint("length(financial_year) = 5", name="ck_invoice_counters_fy_length"),
        sa.CheckConstraint("typeof(next_number) = 'integer' AND next_number > 0", name="ck_invoice_counters_next_positive"),
    )
    op.create_table(
        "daily_receipt_counters",
        sa.Column("business_day_id", sa.Integer(), sa.ForeignKey("business_days.id", ondelete="RESTRICT"), primary_key=True),
        sa.Column("next_number", sa.Integer(), nullable=False),
        sa.CheckConstraint("typeof(next_number) = 'integer' AND next_number > 0", name="ck_daily_receipt_counters_next_positive"),
    )
    op.create_table(
        "invoices",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("invoice_uuid", sa.String(36), nullable=False),
        sa.Column("bill_id", sa.Integer(), sa.ForeignKey("bills.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("invoice_number", sa.String(40), nullable=False),
        sa.Column("financial_year", sa.String(5), nullable=False),
        sa.Column("invoice_sequence", sa.Integer(), nullable=False),
        sa.Column("daily_token", sa.Integer(), nullable=False),
        sa.Column("finalize_key", sa.String(128), nullable=False),
        sa.Column("finalize_fingerprint", sa.String(64), nullable=False),
        sa.Column("business_day_id", sa.Integer(), sa.ForeignKey("business_days.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("shift_id", sa.Integer(), sa.ForeignKey("shifts.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("created_by_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("finalized_by_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("business_date", sa.Date(), nullable=False),
        sa.Column("bill_type", sa.String(16), nullable=False),
        sa.Column("subtotal_paise", sa.Integer(), nullable=False),
        sa.Column("discount_paise", sa.Integer(), nullable=False),
        sa.Column("final_total_paise", sa.Integer(), nullable=False),
        sa.Column("calculation_version", sa.String(32), nullable=False, server_default="v1_no_tax"),
        sa.Column("receipt_label", sa.String(64), nullable=False, server_default="SALES RECEIPT — NOT A TAX INVOICE"),
        sa.Column("receipt_data", sa.Text(), nullable=False),
        sa.Column("finalized_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("bill_id", name="uq_invoices_bill_id"),
        sa.UniqueConstraint("invoice_uuid", name="uq_invoices_invoice_uuid"),
        sa.UniqueConstraint("invoice_number", name="uq_invoices_invoice_number"),
        sa.UniqueConstraint("business_day_id", "daily_token", name="uq_invoices_day_token"),
        sa.CheckConstraint("length(invoice_uuid) = 36", name="ck_invoices_uuid_length"),
        sa.CheckConstraint("length(finalize_key) BETWEEN 1 AND 128", name="ck_invoices_finalize_key"),
        sa.CheckConstraint("length(finalize_fingerprint) = 64", name="ck_invoices_fingerprint"),
        sa.CheckConstraint("calculation_version = 'v1_no_tax'", name="ck_invoices_calculation_version"),
        sa.CheckConstraint("bill_type IN ('counter', 'takeaway')", name="ck_invoices_bill_type"),
        sa.CheckConstraint("receipt_label = 'SALES RECEIPT — NOT A TAX INVOICE'", name="ck_invoices_receipt_label"),
        sa.CheckConstraint("typeof(invoice_sequence) = 'integer' AND invoice_sequence > 0", name="ck_invoices_sequence"),
        sa.CheckConstraint("typeof(daily_token) = 'integer' AND daily_token > 0", name="ck_invoices_daily_token"),
        sa.CheckConstraint("typeof(subtotal_paise) = 'integer' AND subtotal_paise >= 0", name="ck_invoices_subtotal"),
        sa.CheckConstraint("typeof(discount_paise) = 'integer' AND discount_paise BETWEEN 0 AND subtotal_paise", name="ck_invoices_discount"),
        sa.CheckConstraint("typeof(final_total_paise) = 'integer' AND final_total_paise = subtotal_paise - discount_paise", name="ck_invoices_total"),
    )
    for name, columns in (
        ("ix_invoices_finalized_at", ["finalized_at"]),
        ("ix_invoices_business_day_id", ["business_day_id"]),
        ("ix_invoices_shift_id", ["shift_id"]),
        ("ix_invoices_finalizer", ["finalized_by_user_id"]),
    ):
        op.create_index(name, "invoices", columns)

    op.create_table(
        "invoice_items",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("invoice_id", sa.Integer(), sa.ForeignKey("invoices.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("source_bill_item_id", sa.Integer(), sa.ForeignKey("bill_items.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("product_id", sa.Integer(), sa.ForeignKey("products.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("category_id_snapshot", sa.Integer(), sa.ForeignKey("categories.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("category_name_snapshot", sa.String(80), nullable=False),
        sa.Column("line_number", sa.Integer(), nullable=False),
        sa.Column("product_code_snapshot", sa.String(32), nullable=False),
        sa.Column("product_name_snapshot", sa.String(120), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("unit_price_paise", sa.Integer(), nullable=False),
        sa.Column("line_total_paise", sa.Integer(), nullable=False),
        sa.UniqueConstraint("invoice_id", "line_number", name="uq_invoice_items_line"),
        sa.CheckConstraint("line_number > 0", name="ck_invoice_items_line_positive"),
        sa.CheckConstraint("typeof(quantity) = 'integer' AND quantity > 0", name="ck_invoice_items_quantity"),
        sa.CheckConstraint("typeof(unit_price_paise) = 'integer' AND unit_price_paise >= 0", name="ck_invoice_items_unit_price"),
        sa.CheckConstraint("typeof(line_total_paise) = 'integer' AND line_total_paise = quantity * unit_price_paise", name="ck_invoice_items_line_total"),
    )
    op.create_index("ix_invoice_items_product_id", "invoice_items", ["product_id"])
    op.create_index("ix_invoice_items_category_snapshot", "invoice_items", ["category_id_snapshot"])

    op.create_table(
        "invoice_print_attempts",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("invoice_id", sa.Integer(), sa.ForeignKey("invoices.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("actor_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("attempt_number", sa.Integer(), nullable=False),
        sa.Column("printer_name", sa.String(256), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("invoice_id", "attempt_number", name="uq_invoice_print_attempt_number"),
        sa.CheckConstraint("attempt_number > 0", name="ck_invoice_print_attempt_number_positive"),
        sa.CheckConstraint("length(trim(printer_name)) > 0", name="ck_invoice_print_printer_nonempty"),
    )
    op.create_index("ix_invoice_print_attempts_created_at", "invoice_print_attempts", ["created_at"])
    op.create_index("ix_invoice_print_attempts_actor", "invoice_print_attempts", ["actor_user_id"])

    op.create_table(
        "payments",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("invoice_id", sa.Integer(), sa.ForeignKey("invoices.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("method", sa.String(8), nullable=False),
        sa.Column("amount_paise", sa.Integer(), nullable=False),
        sa.Column("tendered_paise", sa.Integer()),
        sa.Column("change_paise", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("reference", sa.String(128)),
        sa.Column("recorded_by_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("confirmed_by_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("method IN ('cash', 'upi', 'card')", name="ck_payments_method"),
        sa.CheckConstraint("typeof(amount_paise) = 'integer' AND amount_paise >= 0", name="ck_payments_amount"),
        sa.CheckConstraint("(method = 'cash' AND typeof(tendered_paise) = 'integer' AND tendered_paise >= amount_paise AND change_paise = tendered_paise - amount_paise AND confirmed_by_user_id IS NULL) OR (method IN ('upi', 'card') AND tendered_paise IS NULL AND change_paise = 0 AND confirmed_by_user_id IS NOT NULL)", name="ck_payments_tender_and_change"),
    )
    op.create_index("ix_payments_method", "payments", ["method"])
    op.create_index("ix_payments_created_at", "payments", ["created_at"])

    op.create_table(
        "refunds",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("invoice_id", sa.Integer(), sa.ForeignKey("invoices.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("shift_id", sa.Integer(), sa.ForeignKey("shifts.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("amount_paise", sa.Integer(), nullable=False),
        sa.Column("method", sa.String(8), nullable=False),
        sa.Column("reference", sa.String(128)),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("idempotency_key", sa.String(128), nullable=False),
        sa.Column("created_by_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("idempotency_key", name="uq_refunds_idempotency_key"),
        sa.CheckConstraint("length(trim(reason)) > 0", name="ck_refunds_reason"),
        sa.CheckConstraint("method IN ('cash', 'upi', 'card')", name="ck_refunds_method"),
        sa.CheckConstraint("typeof(amount_paise) = 'integer' AND amount_paise > 0", name="ck_refunds_amount"),
    )
    op.create_index("ix_refunds_invoice_id", "refunds", ["invoice_id"])
    op.create_index("ix_refunds_shift_id", "refunds", ["shift_id"])
    op.create_index("ix_refunds_created_at", "refunds", ["created_at"])

    op.create_table(
        "cancellation_requests",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("invoice_id", sa.Integer(), sa.ForeignKey("invoices.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("requested_by_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("decided_by_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT")),
        sa.Column("payout_shift_id", sa.Integer(), sa.ForeignKey("shifts.id", ondelete="RESTRICT")),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="pending"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("decided_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint("status IN ('pending', 'approved', 'rejected')", name="ck_cancellation_requests_status"),
        sa.CheckConstraint("length(trim(reason)) > 0", name="ck_cancellation_requests_reason"),
        sa.CheckConstraint("(status = 'pending' AND decided_by_user_id IS NULL AND decided_at IS NULL AND payout_shift_id IS NULL) OR (status = 'approved' AND decided_by_user_id IS NOT NULL AND decided_at IS NOT NULL AND payout_shift_id IS NOT NULL) OR (status = 'rejected' AND decided_by_user_id IS NOT NULL AND decided_at IS NOT NULL AND payout_shift_id IS NULL)", name="ck_cancellation_requests_decision"),
    )
    op.create_index("ix_cancellation_requests_status", "cancellation_requests", ["status"])
    op.create_index("ix_cancellation_requests_invoice", "cancellation_requests", ["invoice_id"])
    op.create_index(
        "uq_cancellation_request_pending",
        "cancellation_requests",
        ["invoice_id"],
        unique=True,
        sqlite_where=sa.text("status = 'pending'"),
    )
    op.create_index(
        "uq_cancellation_request_approved",
        "cancellation_requests",
        ["invoice_id"],
        unique=True,
        sqlite_where=sa.text("status = 'approved'"),
    )

    op.create_table(
        "day_closing_snapshots",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("business_day_id", sa.Integer(), sa.ForeignKey("business_days.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("closed_by_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("snapshot_json", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("business_day_id", name="uq_day_closing_snapshot_day"),
    )
    op.create_index("ix_day_closing_snapshots_created_at", "day_closing_snapshots", ["created_at"])

    op.create_table(
        "financial_chain",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("entity_type", sa.String(32), nullable=False),
        sa.Column("entity_id", sa.String(64), nullable=False),
        sa.Column("payload_json", sa.Text(), nullable=False),
        sa.Column("hash_version", sa.String(32), nullable=False, server_default="canonical-json-v1"),
        sa.Column("prev_hash", sa.String(64), nullable=False),
        sa.Column("row_hash", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("length(prev_hash) = 64", name="ck_financial_chain_prev_hash"),
        sa.CheckConstraint("length(row_hash) = 64", name="ck_financial_chain_row_hash"),
        sa.CheckConstraint("hash_version = 'canonical-json-v1'", name="ck_financial_chain_hash_version"),
    )
    op.create_index("ix_financial_chain_entity", "financial_chain", ["entity_type", "entity_id"])

    # Existing price history is incorporated before the new financial chain is exposed.
    connection = op.get_bind()
    histories = connection.execute(
        sa.text(
            "SELECT id, product_id, old_price_paise, new_price_paise, changed_by, "
            "reason, effective_from FROM price_history ORDER BY id"
        )
    ).mappings()
    for row in histories:
        _append_chain(
            connection,
            "product_price_history",
            str(row["id"]),
            {
                "id": row["id"],
                "product_id": row["product_id"],
                "old_price_paise": row["old_price_paise"],
                "new_price_paise": row["new_price_paise"],
                "changed_by": row["changed_by"],
                "reason": row["reason"],
                "effective_from": str(row["effective_from"]),
            },
        )

    # A finalized bill is represented by its immutable invoice. The old draft tables remain
    # additive and their source rows are frozen by these guards.
    op.execute("CREATE TRIGGER invoices_no_update BEFORE UPDATE ON invoices BEGIN SELECT RAISE(ABORT, 'invoices are immutable'); END")
    op.execute("CREATE TRIGGER invoices_no_delete BEFORE DELETE ON invoices BEGIN SELECT RAISE(ABORT, 'invoices are immutable'); END")
    for table in ("invoice_items", "payments", "invoice_print_attempts", "refunds", "day_closing_snapshots", "financial_chain"):
        op.execute(f"CREATE TRIGGER {table}_no_update BEFORE UPDATE ON {table} BEGIN SELECT RAISE(ABORT, '{table} are append-only'); END")
        op.execute(f"CREATE TRIGGER {table}_no_delete BEFORE DELETE ON {table} BEGIN SELECT RAISE(ABORT, '{table} are append-only'); END")
    op.execute("CREATE TRIGGER cancellation_requests_no_delete BEFORE DELETE ON cancellation_requests BEGIN SELECT RAISE(ABORT, 'cancellation history cannot be deleted'); END")
    op.execute("""
        CREATE TRIGGER cancellation_requests_update_once
        BEFORE UPDATE ON cancellation_requests
        FOR EACH ROW WHEN OLD.status <> 'pending'
          OR NEW.invoice_id IS NOT OLD.invoice_id
          OR NEW.requested_by_user_id IS NOT OLD.requested_by_user_id
          OR NEW.reason IS NOT OLD.reason
          OR NEW.created_at IS NOT OLD.created_at
          OR NEW.status = 'pending'
        BEGIN SELECT RAISE(ABORT, 'cancellation decisions are one-time'); END
    """)
    op.execute("""
        CREATE TRIGGER financial_chain_link_guard BEFORE INSERT ON financial_chain
        FOR EACH ROW WHEN NEW.prev_hash <> COALESCE((SELECT row_hash FROM financial_chain ORDER BY id DESC LIMIT 1), '0000000000000000000000000000000000000000000000000000000000000000')
        BEGIN SELECT RAISE(ABORT, 'financial hash chain predecessor mismatch'); END
    """)
    op.execute("""
        CREATE TRIGGER financial_chain_invoice_complete
        BEFORE INSERT ON financial_chain FOR EACH ROW
        WHEN NEW.entity_type='invoice' AND (
          NOT EXISTS (SELECT 1 FROM invoices WHERE id=CAST(NEW.entity_id AS INTEGER))
          OR (SELECT count(*) FROM invoice_items WHERE invoice_id=CAST(NEW.entity_id AS INTEGER)) = 0
          OR (SELECT coalesce(sum(line_total_paise),0) FROM invoice_items WHERE invoice_id=CAST(NEW.entity_id AS INTEGER))
             <> (SELECT subtotal_paise FROM invoices WHERE id=CAST(NEW.entity_id AS INTEGER))
          OR (SELECT coalesce(sum(amount_paise),0) FROM payments WHERE invoice_id=CAST(NEW.entity_id AS INTEGER))
             <> (SELECT final_total_paise FROM invoices WHERE id=CAST(NEW.entity_id AS INTEGER))
          OR EXISTS (SELECT 1 FROM financial_chain WHERE entity_type='invoice' AND entity_id=NEW.entity_id)
        )
        BEGIN SELECT RAISE(ABORT, 'invoice chain entry requires complete items and payments'); END
    """)
    op.execute("""
        CREATE TRIGGER payments_no_insert_after_finalization
        BEFORE INSERT ON payments FOR EACH ROW
        WHEN EXISTS (SELECT 1 FROM financial_chain WHERE entity_type='invoice' AND entity_id=CAST(NEW.invoice_id AS TEXT))
        BEGIN SELECT RAISE(ABORT, 'payments for a finalized sale cannot be added'); END
    """)
    op.execute("""
        CREATE TRIGGER shifts_cash_close_evidence
        BEFORE UPDATE OF status ON shifts
        FOR EACH ROW WHEN OLD.status='open' AND NEW.status='closed' AND (
          NEW.expected_cash_paise IS NULL OR NEW.counted_cash_paise IS NULL
          OR NEW.cash_difference_paise IS NOT (NEW.counted_cash_paise - NEW.expected_cash_paise)
          OR (NEW.cash_difference_paise <> 0 AND length(trim(COALESCE(NEW.cash_difference_reason,''))) = 0)
        )
        BEGIN SELECT RAISE(ABORT, 'shift closure requires cash difference and explanation'); END
    """)
    op.execute("""
        CREATE TRIGGER shifts_cash_amounts_valid_insert
        BEFORE INSERT ON shifts FOR EACH ROW
        WHEN (NEW.expected_cash_paise IS NOT NULL AND (typeof(NEW.expected_cash_paise) <> 'integer' OR NEW.expected_cash_paise < 0))
          OR (NEW.cash_difference_paise IS NOT NULL AND typeof(NEW.cash_difference_paise) <> 'integer')
        BEGIN SELECT RAISE(ABORT, 'shift cash values must be integer paise'); END
    """)
    op.execute("""
        CREATE TRIGGER shifts_cash_amounts_valid_update
        BEFORE UPDATE OF expected_cash_paise, cash_difference_paise ON shifts
        FOR EACH ROW
        WHEN (NEW.expected_cash_paise IS NOT NULL AND (typeof(NEW.expected_cash_paise) <> 'integer' OR NEW.expected_cash_paise < 0))
          OR (NEW.cash_difference_paise IS NOT NULL AND typeof(NEW.cash_difference_paise) <> 'integer')
        BEGIN SELECT RAISE(ABORT, 'shift cash values must be integer paise'); END
    """)
    op.execute("""
        CREATE TRIGGER finalized_bills_no_update BEFORE UPDATE ON bills
        FOR EACH ROW WHEN EXISTS (SELECT 1 FROM invoices WHERE bill_id=OLD.id)
          AND NOT (
            OLD.finalized_at IS NULL
            AND NEW.finalized_at = (SELECT finalized_at FROM invoices WHERE bill_id=OLD.id)
            AND NEW.updated_at = (SELECT finalized_at FROM invoices WHERE bill_id=OLD.id)
            AND NEW.bill_uuid IS OLD.bill_uuid
            AND NEW.client_request_uuid IS OLD.client_request_uuid
            AND NEW.request_fingerprint IS OLD.request_fingerprint
            AND NEW.request_hash_version IS OLD.request_hash_version
            AND NEW.created_by_user_id IS OLD.created_by_user_id
            AND NEW.current_operator_user_id IS OLD.current_operator_user_id
            AND NEW.business_day_id IS OLD.business_day_id
            AND NEW.shift_id IS OLD.shift_id
            AND NEW.bill_type IS OLD.bill_type
            AND NEW.status IS OLD.status
            AND NEW.version IS OLD.version
            AND NEW.subtotal_paise IS OLD.subtotal_paise
            AND NEW.discount_paise IS OLD.discount_paise
            AND NEW.final_total_paise IS OLD.final_total_paise
            AND NEW.discount_input_type IS OLD.discount_input_type
            AND NEW.discount_input_value IS OLD.discount_input_value
            AND NEW.discount_reason IS OLD.discount_reason
            AND NEW.discount_actor_user_id IS OLD.discount_actor_user_id
            AND NEW.discount_approver_user_id IS OLD.discount_approver_user_id
            AND NEW.discount_approved_at IS OLD.discount_approved_at
            AND NEW.created_at IS OLD.created_at
            AND NEW.discarded_at IS OLD.discarded_at
          )
        BEGIN SELECT RAISE(ABORT, 'finalized bill snapshots are immutable'); END
    """)
    op.execute("""
        CREATE TRIGGER bills_finalized_at_matches_invoice
        BEFORE UPDATE OF finalized_at ON bills
        FOR EACH ROW WHEN NEW.finalized_at IS NOT NULL AND NOT EXISTS (
          SELECT 1 FROM invoices WHERE bill_id=NEW.id AND finalized_at=NEW.finalized_at
        )
        BEGIN SELECT RAISE(ABORT, 'bill finalization marker requires its invoice'); END
    """)
    op.execute("""
        CREATE TRIGGER invoices_mark_bill_finalized
        AFTER INSERT ON invoices
        FOR EACH ROW BEGIN
          UPDATE bills SET finalized_at=NEW.finalized_at, updated_at=NEW.finalized_at
          WHERE id=NEW.bill_id;
        END
    """)
    for operation in ("INSERT", "UPDATE", "DELETE"):
        op.execute(f"""
            CREATE TRIGGER finalized_bill_items_no_{operation.lower()}
            BEFORE {operation} ON bill_items FOR EACH ROW
            WHEN EXISTS (
                SELECT 1 FROM invoices WHERE bill_id={"NEW" if operation != "DELETE" else "OLD"}.bill_id
            )
            BEGIN SELECT RAISE(ABORT, 'finalized bill items are immutable'); END
        """)

    # Replace close guards to include cancellation requests and exclude invoices
    # whose immutable snapshots have completed their draft lifecycle.
    op.execute("DROP TRIGGER IF EXISTS business_days_close_requires_no_open_shifts_or_held_bills")
    op.execute("DROP TRIGGER IF EXISTS shifts_close_requires_no_active_bills")
    op.execute("""
        CREATE TRIGGER business_days_close_requires_no_open_shifts_or_held_bills
        BEFORE UPDATE OF status ON business_days
        FOR EACH ROW WHEN OLD.status='open' AND NEW.status='closed' AND (
          EXISTS (SELECT 1 FROM shifts WHERE business_day_id=OLD.id AND status='open')
          OR EXISTS (
            SELECT 1 FROM bills b WHERE b.business_day_id=OLD.id AND b.status IN ('draft','held')
              AND NOT EXISTS (SELECT 1 FROM invoices i WHERE i.bill_id=b.id)
          )
          OR EXISTS (SELECT 1 FROM cancellation_requests c JOIN invoices i ON i.id=c.invoice_id
                     WHERE i.business_day_id=OLD.id AND c.status='pending')
        )
        BEGIN SELECT RAISE(ABORT, 'business day cannot close while shifts, active bills or cancellation requests remain'); END
    """)
    op.execute("""
        CREATE TRIGGER shifts_close_requires_no_active_bills
        BEFORE UPDATE OF status ON shifts
        FOR EACH ROW WHEN OLD.status='open' AND NEW.status='closed' AND EXISTS (
          SELECT 1 FROM bills b WHERE b.shift_id=OLD.id AND b.status IN ('draft','held')
            AND NOT EXISTS (SELECT 1 FROM invoices i WHERE i.bill_id=b.id)
        )
        BEGIN SELECT RAISE(ABORT, 'shift cannot close while draft or held bills remain'); END
    """)


def downgrade() -> None:
    for trigger in (
        "business_days_close_requires_no_open_shifts_or_held_bills",
        "shifts_close_requires_no_active_bills",
        "finalized_bills_no_update",
        "bills_finalized_at_matches_invoice",
        "invoices_mark_bill_finalized",
        "finalized_bill_items_no_insert",
        "finalized_bill_items_no_update",
        "finalized_bill_items_no_delete",
        "financial_chain_link_guard",
        "financial_chain_invoice_complete",
        "payments_no_insert_after_finalization",
        "shifts_cash_close_evidence",
        "shifts_cash_amounts_valid_insert",
        "shifts_cash_amounts_valid_update",
        "cancellation_requests_update_once",
        "cancellation_requests_no_delete",
        "invoices_no_update",
        "invoices_no_delete",
        "invoice_items_no_update",
        "invoice_items_no_delete",
        "payments_no_update",
        "payments_no_delete",
        "refunds_no_update",
        "refunds_no_delete",
        "day_closing_snapshots_no_update",
        "day_closing_snapshots_no_delete",
        "financial_chain_no_update",
        "financial_chain_no_delete",
    ):
        op.execute(f"DROP TRIGGER IF EXISTS {trigger}")
    # Restore the pre-revision guards exactly for disposable database rollback tests.
    op.execute("""
        CREATE TRIGGER business_days_close_requires_no_open_shifts_or_held_bills
        BEFORE UPDATE OF status ON business_days
        FOR EACH ROW WHEN OLD.status='open' AND NEW.status='closed' AND (
            EXISTS (SELECT 1 FROM shifts WHERE business_day_id=OLD.id AND status='open')
            OR EXISTS (SELECT 1 FROM bills WHERE business_day_id=OLD.id AND status IN ('draft','held'))
        )
        BEGIN SELECT RAISE(ABORT, 'business day cannot close while shifts or active bills remain'); END
    """)
    op.execute("""
        CREATE TRIGGER shifts_close_requires_no_active_bills
        BEFORE UPDATE OF status ON shifts
        FOR EACH ROW WHEN OLD.status='open' AND NEW.status='closed' AND EXISTS (
            SELECT 1 FROM bills WHERE shift_id=OLD.id AND status IN ('draft','held')
        )
        BEGIN SELECT RAISE(ABORT, 'shift cannot close while draft or held bills remain'); END
    """)
    for table in ("financial_chain", "day_closing_snapshots", "cancellation_requests", "refunds", "payments", "invoice_print_attempts", "invoice_items", "invoices", "daily_receipt_counters", "invoice_counters", "receipt_settings"):
        op.drop_table(table)
    op.drop_column("shifts", "cash_difference_reason")
    op.drop_column("shifts", "cash_difference_paise")
    op.drop_column("shifts", "expected_cash_paise")
    op.drop_column("bills", "finalized_at")
