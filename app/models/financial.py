from __future__ import annotations

from datetime import UTC, date, datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    DDL,
    CheckConstraint,
    Date,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    event,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base
from app.database.utc_datetime import UTCDateTime

if TYPE_CHECKING:
    from app.models.bill import Bill
    from app.models.shift import Shift
    from app.models.user import User


class ReceiptSettings(Base):
    __tablename__ = "receipt_settings"
    __table_args__ = (
        CheckConstraint("id = 1", name="ck_receipt_settings_singleton"),
        CheckConstraint(
            "length(trim(reference_prefix)) BETWEEN 1 AND 12",
            name="ck_receipt_settings_prefix",
        ),
        Index("ix_receipt_settings_updated_by", "updated_by_user_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    reference_prefix: Mapped[str] = mapped_column(
        String(12), nullable=False, default="TM", server_default=text("'TM'")
    )
    updated_by_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), nullable=False, default=lambda: datetime.now(UTC),
        server_default=func.current_timestamp(),
    )


class InvoiceCounter(Base):
    __tablename__ = "invoice_counters"
    __table_args__ = (
        CheckConstraint("length(financial_year) = 5", name="ck_invoice_counters_fy_length"),
        CheckConstraint(
            "typeof(next_number) = 'integer' AND next_number > 0",
            name="ck_invoice_counters_next_positive",
        ),
    )

    financial_year: Mapped[str] = mapped_column(String(5), primary_key=True)
    next_number: Mapped[int] = mapped_column(Integer, nullable=False, default=1)


class DailyReceiptCounter(Base):
    __tablename__ = "daily_receipt_counters"
    __table_args__ = (
        CheckConstraint(
            "typeof(next_number) = 'integer' AND next_number > 0",
            name="ck_daily_receipt_counters_next_positive",
        ),
    )

    business_day_id: Mapped[int] = mapped_column(
        ForeignKey("business_days.id", ondelete="RESTRICT"), primary_key=True
    )
    next_number: Mapped[int] = mapped_column(Integer, nullable=False, default=1)


class Invoice(Base):
    __tablename__ = "invoices"
    __table_args__ = (
        UniqueConstraint("bill_id", name="uq_invoices_bill_id"),
        UniqueConstraint("invoice_uuid", name="uq_invoices_invoice_uuid"),
        UniqueConstraint("invoice_number", name="uq_invoices_invoice_number"),
        UniqueConstraint("business_day_id", "daily_token", name="uq_invoices_day_token"),
        CheckConstraint("length(invoice_uuid) = 36", name="ck_invoices_uuid_length"),
        CheckConstraint("length(finalize_key) BETWEEN 1 AND 128", name="ck_invoices_finalize_key"),
        CheckConstraint("length(finalize_fingerprint) = 64", name="ck_invoices_fingerprint"),
        CheckConstraint("calculation_version = 'v1_no_tax'", name="ck_invoices_calculation_version"),
        CheckConstraint("bill_type IN ('counter', 'takeaway')", name="ck_invoices_bill_type"),
        CheckConstraint("receipt_label = 'SALES RECEIPT — NOT A TAX INVOICE'", name="ck_invoices_receipt_label"),
        CheckConstraint("typeof(invoice_sequence) = 'integer' AND invoice_sequence > 0", name="ck_invoices_sequence"),
        CheckConstraint("typeof(daily_token) = 'integer' AND daily_token > 0", name="ck_invoices_daily_token"),
        CheckConstraint("typeof(subtotal_paise) = 'integer' AND subtotal_paise >= 0", name="ck_invoices_subtotal"),
        CheckConstraint("typeof(discount_paise) = 'integer' AND discount_paise BETWEEN 0 AND subtotal_paise", name="ck_invoices_discount"),
        CheckConstraint("typeof(final_total_paise) = 'integer' AND final_total_paise = subtotal_paise - discount_paise", name="ck_invoices_total"),
        Index("ix_invoices_finalized_at", "finalized_at"),
        Index("ix_invoices_business_day_id", "business_day_id"),
        Index("ix_invoices_shift_id", "shift_id"),
        Index("ix_invoices_finalizer", "finalized_by_user_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    invoice_uuid: Mapped[str] = mapped_column(String(36), nullable=False)
    bill_id: Mapped[int] = mapped_column(ForeignKey("bills.id", ondelete="RESTRICT"), nullable=False)
    invoice_number: Mapped[str] = mapped_column(String(40), nullable=False)
    financial_year: Mapped[str] = mapped_column(String(5), nullable=False)
    invoice_sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    daily_token: Mapped[int] = mapped_column(Integer, nullable=False)
    finalize_key: Mapped[str] = mapped_column(String(128), nullable=False)
    finalize_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    business_day_id: Mapped[int] = mapped_column(ForeignKey("business_days.id", ondelete="RESTRICT"), nullable=False)
    shift_id: Mapped[int] = mapped_column(ForeignKey("shifts.id", ondelete="RESTRICT"), nullable=False)
    created_by_user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    finalized_by_user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    business_date: Mapped[date] = mapped_column(Date, nullable=False)
    bill_type: Mapped[str] = mapped_column(String(16), nullable=False)
    subtotal_paise: Mapped[int] = mapped_column(Integer, nullable=False)
    discount_paise: Mapped[int] = mapped_column(Integer, nullable=False)
    final_total_paise: Mapped[int] = mapped_column(Integer, nullable=False)
    calculation_version: Mapped[str] = mapped_column(String(32), nullable=False, default="v1_no_tax", server_default=text("'v1_no_tax'"))
    receipt_label: Mapped[str] = mapped_column(String(64), nullable=False, default="SALES RECEIPT — NOT A TAX INVOICE", server_default=text("'SALES RECEIPT — NOT A TAX INVOICE'"))
    receipt_data: Mapped[str] = mapped_column(Text, nullable=False)
    finalized_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)

    bill: Mapped[Bill] = relationship(back_populates="invoice")
    creator: Mapped[User] = relationship(foreign_keys=[created_by_user_id])
    finalizer: Mapped[User] = relationship(foreign_keys=[finalized_by_user_id])
    items: Mapped[list[InvoiceItem]] = relationship(back_populates="invoice", order_by="InvoiceItem.line_number", passive_deletes="all")
    payments: Mapped[list[Payment]] = relationship(back_populates="invoice", passive_deletes="all")
    refunds: Mapped[list[Refund]] = relationship(back_populates="invoice", passive_deletes="all")
    print_attempts: Mapped[list[InvoicePrintAttempt]] = relationship(
        back_populates="invoice", order_by="InvoicePrintAttempt.attempt_number", passive_deletes="all"
    )


class InvoiceItem(Base):
    __tablename__ = "invoice_items"
    __table_args__ = (
        UniqueConstraint("invoice_id", "line_number", name="uq_invoice_items_line"),
        CheckConstraint("line_number > 0", name="ck_invoice_items_line_positive"),
        CheckConstraint("typeof(quantity) = 'integer' AND quantity > 0", name="ck_invoice_items_quantity"),
        CheckConstraint("typeof(unit_price_paise) = 'integer' AND unit_price_paise >= 0", name="ck_invoice_items_unit_price"),
        CheckConstraint("typeof(line_total_paise) = 'integer' AND line_total_paise = quantity * unit_price_paise", name="ck_invoice_items_line_total"),
        Index("ix_invoice_items_product_id", "product_id"),
        Index("ix_invoice_items_category_snapshot", "category_id_snapshot"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    invoice_id: Mapped[int] = mapped_column(ForeignKey("invoices.id", ondelete="RESTRICT"), nullable=False)
    source_bill_item_id: Mapped[int] = mapped_column(ForeignKey("bill_items.id", ondelete="RESTRICT"), nullable=False)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id", ondelete="RESTRICT"), nullable=False)
    category_id_snapshot: Mapped[int] = mapped_column(ForeignKey("categories.id", ondelete="RESTRICT"), nullable=False)
    category_name_snapshot: Mapped[str] = mapped_column(String(80), nullable=False)
    line_number: Mapped[int] = mapped_column(Integer, nullable=False)
    product_code_snapshot: Mapped[str] = mapped_column(String(32), nullable=False)
    product_name_snapshot: Mapped[str] = mapped_column(String(120), nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    unit_price_paise: Mapped[int] = mapped_column(Integer, nullable=False)
    line_total_paise: Mapped[int] = mapped_column(Integer, nullable=False)

    invoice: Mapped[Invoice] = relationship(back_populates="items")


class Payment(Base):
    __tablename__ = "payments"
    __table_args__ = (
        CheckConstraint("method IN ('cash', 'upi', 'card')", name="ck_payments_method"),
        CheckConstraint("typeof(amount_paise) = 'integer' AND amount_paise >= 0", name="ck_payments_amount"),
        CheckConstraint(
            "(method = 'cash' AND typeof(tendered_paise) = 'integer' AND tendered_paise >= amount_paise AND change_paise = tendered_paise - amount_paise AND confirmed_by_user_id IS NULL) OR "
            "(method IN ('upi', 'card') AND tendered_paise IS NULL AND change_paise = 0 AND confirmed_by_user_id IS NOT NULL)",
            name="ck_payments_tender_and_change",
        ),
        Index("ix_payments_method", "method"),
        Index("ix_payments_created_at", "created_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    invoice_id: Mapped[int] = mapped_column(ForeignKey("invoices.id", ondelete="RESTRICT"), nullable=False)
    method: Mapped[str] = mapped_column(String(8), nullable=False)
    amount_paise: Mapped[int] = mapped_column(Integer, nullable=False)
    tendered_paise: Mapped[int | None] = mapped_column(Integer, nullable=True)
    change_paise: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default=text("0"))
    reference: Mapped[str | None] = mapped_column(String(128), nullable=True)
    recorded_by_user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    confirmed_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)

    invoice: Mapped[Invoice] = relationship(back_populates="payments")


class InvoicePrintAttempt(Base):
    __tablename__ = "invoice_print_attempts"
    __table_args__ = (
        UniqueConstraint("invoice_id", "attempt_number", name="uq_invoice_print_attempt_number"),
        CheckConstraint("attempt_number > 0", name="ck_invoice_print_attempt_number_positive"),
        CheckConstraint("length(trim(printer_name)) > 0", name="ck_invoice_print_printer_nonempty"),
        Index("ix_invoice_print_attempts_created_at", "created_at"),
        Index("ix_invoice_print_attempts_actor", "actor_user_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    invoice_id: Mapped[int] = mapped_column(ForeignKey("invoices.id", ondelete="RESTRICT"), nullable=False)
    actor_user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    attempt_number: Mapped[int] = mapped_column(Integer, nullable=False)
    printer_name: Mapped[str] = mapped_column(String(256), nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)

    invoice: Mapped[Invoice] = relationship(back_populates="print_attempts")


class Refund(Base):
    __tablename__ = "refunds"
    __table_args__ = (
        UniqueConstraint("idempotency_key", name="uq_refunds_idempotency_key"),
        CheckConstraint("length(trim(reason)) > 0", name="ck_refunds_reason"),
        CheckConstraint("method IN ('cash', 'upi', 'card')", name="ck_refunds_method"),
        CheckConstraint("typeof(amount_paise) = 'integer' AND amount_paise > 0", name="ck_refunds_amount"),
        Index("ix_refunds_invoice_id", "invoice_id"),
        Index("ix_refunds_shift_id", "shift_id"),
        Index("ix_refunds_created_at", "created_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    invoice_id: Mapped[int] = mapped_column(ForeignKey("invoices.id", ondelete="RESTRICT"), nullable=False)
    shift_id: Mapped[int] = mapped_column(ForeignKey("shifts.id", ondelete="RESTRICT"), nullable=False)
    amount_paise: Mapped[int] = mapped_column(Integer, nullable=False)
    method: Mapped[str] = mapped_column(String(8), nullable=False)
    reference: Mapped[str | None] = mapped_column(String(128), nullable=True)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    created_by_user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)

    invoice: Mapped[Invoice] = relationship(back_populates="refunds")


class CancellationRequest(Base):
    __tablename__ = "cancellation_requests"
    __table_args__ = (
        CheckConstraint("status IN ('pending', 'approved', 'rejected')", name="ck_cancellation_requests_status"),
        CheckConstraint("length(trim(reason)) > 0", name="ck_cancellation_requests_reason"),
        CheckConstraint(
            "(status = 'pending' AND decided_by_user_id IS NULL AND decided_at IS NULL "
            "AND payout_shift_id IS NULL) OR "
            "(status = 'approved' AND decided_by_user_id IS NOT NULL AND decided_at IS NOT NULL "
            "AND payout_shift_id IS NOT NULL) OR "
            "(status = 'rejected' AND decided_by_user_id IS NOT NULL AND decided_at IS NOT NULL "
            "AND payout_shift_id IS NULL)",
            name="ck_cancellation_requests_decision",
        ),
        Index("ix_cancellation_requests_status", "status"),
        Index("ix_cancellation_requests_invoice", "invoice_id"),
        Index(
            "uq_cancellation_request_pending",
            "invoice_id",
            unique=True,
            sqlite_where=text("status = 'pending'"),
        ),
        Index(
            "uq_cancellation_request_approved",
            "invoice_id",
            unique=True,
            sqlite_where=text("status = 'approved'"),
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    invoice_id: Mapped[int] = mapped_column(ForeignKey("invoices.id", ondelete="RESTRICT"), nullable=False)
    requested_by_user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    decided_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), nullable=True)
    payout_shift_id: Mapped[int | None] = mapped_column(ForeignKey("shifts.id", ondelete="RESTRICT"), nullable=True)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending", server_default=text("'pending'"))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    decided_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)

    invoice: Mapped[Invoice] = relationship()
    payout_shift: Mapped[Shift | None] = relationship()


class FinancialChainEntry(Base):
    __tablename__ = "financial_chain"
    __table_args__ = (
        CheckConstraint("length(prev_hash) = 64", name="ck_financial_chain_prev_hash"),
        CheckConstraint("length(row_hash) = 64", name="ck_financial_chain_row_hash"),
        CheckConstraint("hash_version = 'canonical-json-v1'", name="ck_financial_chain_hash_version"),
        Index("ix_financial_chain_entity", "entity_type", "entity_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    entity_type: Mapped[str] = mapped_column(String(32), nullable=False)
    entity_id: Mapped[str] = mapped_column(String(64), nullable=False)
    payload_json: Mapped[str] = mapped_column(Text, nullable=False)
    hash_version: Mapped[str] = mapped_column(String(32), nullable=False, default="canonical-json-v1", server_default=text("'canonical-json-v1'"))
    prev_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    row_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)


class DayClosingSnapshot(Base):
    __tablename__ = "day_closing_snapshots"
    __table_args__ = (
        UniqueConstraint("business_day_id", name="uq_day_closing_snapshot_day"),
        Index("ix_day_closing_snapshots_created_at", "created_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    business_day_id: Mapped[int] = mapped_column(ForeignKey("business_days.id", ondelete="RESTRICT"), nullable=False)
    closed_by_user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    snapshot_json: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)


for model in (InvoiceItem, Payment, Refund, InvoicePrintAttempt, DayClosingSnapshot, FinancialChainEntry):
    for action in ("UPDATE", "DELETE"):
        event.listen(
            model.__table__,
            "after_create",
            DDL(
                f"CREATE TRIGGER {model.__tablename__}_no_{action.lower()} "
                f"BEFORE {action} ON {model.__tablename__} "
                f"BEGIN SELECT RAISE(ABORT, '{model.__tablename__} are append-only'); END"
            ),
        )

for action in ("UPDATE", "DELETE"):
    event.listen(
        Invoice.__table__,
        "after_create",
        DDL(
            f"CREATE TRIGGER invoices_no_{action.lower()} BEFORE {action} ON invoices "
            "BEGIN SELECT RAISE(ABORT, 'invoices are immutable'); END"
        ),
    )

event.listen(
    FinancialChainEntry.__table__,
    "after_create",
    DDL(
        """
        CREATE TRIGGER financial_chain_link_guard BEFORE INSERT ON financial_chain
        FOR EACH ROW WHEN NEW.prev_hash <> COALESCE(
          (SELECT row_hash FROM financial_chain ORDER BY id DESC LIMIT 1),
          '0000000000000000000000000000000000000000000000000000000000000000'
        )
        BEGIN SELECT RAISE(ABORT, 'financial hash chain predecessor mismatch'); END
        """
    ),
)

event.listen(
    FinancialChainEntry.__table__,
    "after_create",
    DDL(
        """
        CREATE TRIGGER financial_chain_invoice_complete
        BEFORE INSERT ON financial_chain
        FOR EACH ROW WHEN NEW.entity_type='invoice' AND (
          NOT EXISTS (SELECT 1 FROM invoices WHERE id=CAST(NEW.entity_id AS INTEGER))
          OR (SELECT count(*) FROM invoice_items WHERE invoice_id=CAST(NEW.entity_id AS INTEGER)) = 0
          OR (SELECT coalesce(sum(line_total_paise),0) FROM invoice_items WHERE invoice_id=CAST(NEW.entity_id AS INTEGER))
             <> (SELECT subtotal_paise FROM invoices WHERE id=CAST(NEW.entity_id AS INTEGER))
          OR (SELECT coalesce(sum(amount_paise),0) FROM payments WHERE invoice_id=CAST(NEW.entity_id AS INTEGER))
             <> (SELECT final_total_paise FROM invoices WHERE id=CAST(NEW.entity_id AS INTEGER))
          OR EXISTS (SELECT 1 FROM financial_chain WHERE entity_type='invoice' AND entity_id=NEW.entity_id)
        )
        BEGIN SELECT RAISE(ABORT, 'invoice chain entry requires complete items and payments'); END
        """
    ),
)

event.listen(
    Payment.__table__,
    "after_create",
    DDL(
        """
        CREATE TRIGGER payments_no_insert_after_finalization
        BEFORE INSERT ON payments
        FOR EACH ROW WHEN EXISTS (
          SELECT 1 FROM financial_chain
          WHERE entity_type='invoice' AND entity_id=CAST(NEW.invoice_id AS TEXT)
        )
        BEGIN SELECT RAISE(ABORT, 'payments for a finalized sale cannot be added'); END
        """
    ),
)

event.listen(
    CancellationRequest.__table__,
    "after_create",
    DDL(
        """
        CREATE TRIGGER cancellation_requests_no_delete BEFORE DELETE ON cancellation_requests
        BEGIN SELECT RAISE(ABORT, 'cancellation history cannot be deleted'); END
        """
    ),
)
event.listen(
    CancellationRequest.__table__,
    "after_create",
    DDL(
        """
        CREATE TRIGGER cancellation_requests_update_once
        BEFORE UPDATE ON cancellation_requests
        FOR EACH ROW WHEN OLD.status <> 'pending'
          OR NEW.invoice_id IS NOT OLD.invoice_id
          OR NEW.requested_by_user_id IS NOT OLD.requested_by_user_id
          OR NEW.reason IS NOT OLD.reason
          OR NEW.created_at IS NOT OLD.created_at
          OR NEW.status = 'pending'
        BEGIN SELECT RAISE(ABORT, 'cancellation decisions are one-time'); END
        """
    ),
)

# Invoice insertion marks its source bill finalized. The only allowed bill update
# after invoice insertion is this one-time marker transition; all other source fields
# must stay byte-for-byte the same.
event.listen(
    Invoice.__table__,
    "after_create",
    DDL(
        """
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
        """
    ),
)
event.listen(
    Invoice.__table__,
    "after_create",
    DDL(
        """
        CREATE TRIGGER bills_finalized_at_matches_invoice
        BEFORE UPDATE OF finalized_at ON bills
        FOR EACH ROW
        WHEN NEW.finalized_at IS NOT NULL AND NOT EXISTS (
            SELECT 1 FROM invoices
            WHERE bill_id=NEW.id AND finalized_at=NEW.finalized_at
        )
        BEGIN SELECT RAISE(ABORT, 'bill finalization marker requires its invoice'); END
        """
    ),
)
event.listen(
    Invoice.__table__,
    "after_create",
    DDL(
        """
        CREATE TRIGGER invoices_mark_bill_finalized
        AFTER INSERT ON invoices
        FOR EACH ROW
        BEGIN
            UPDATE bills SET finalized_at=NEW.finalized_at, updated_at=NEW.finalized_at
            WHERE id=NEW.bill_id;
        END
        """
    ),
)
for action, reference in (("INSERT", "NEW"), ("UPDATE", "NEW"), ("DELETE", "OLD")):
    event.listen(
        Invoice.__table__,
        "after_create",
        DDL(
            f"""
            CREATE TRIGGER finalized_bill_items_no_{action.lower()}
            BEFORE {action} ON bill_items FOR EACH ROW
            WHEN EXISTS (SELECT 1 FROM invoices WHERE bill_id={reference}.bill_id)
            BEGIN SELECT RAISE(ABORT, 'finalized bill items are immutable'); END
            """
        ),
    )
