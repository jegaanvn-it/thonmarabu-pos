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
    from app.models.business_day import BusinessDay
    from app.models.financial import Invoice
    from app.models.product import Product
    from app.models.role import Role
    from app.models.shift import Shift
    from app.models.user import User


class BillingSettings(Base):
    __tablename__ = "billing_settings"
    __table_args__ = (
        CheckConstraint("id = 1", name="ck_billing_settings_singleton"),
        CheckConstraint(
            "typeof(max_quantity_per_line) = 'integer' AND max_quantity_per_line > 0",
            name="ck_billing_settings_max_quantity_positive",
        ),
        Index("ix_billing_settings_updated_by_user_id", "updated_by_user_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    max_quantity_per_line: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=99,
        server_default=text("99"),
    )
    updated_by_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=True,
    )
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime(),
        nullable=False,
        default=lambda: datetime.now(UTC),
        onupdate=lambda: datetime.now(UTC),
        server_default=func.current_timestamp(),
    )
    updated_by: Mapped[User | None] = relationship()


class DiscountPolicy(Base):
    __tablename__ = "discount_policies"
    __table_args__ = (
        UniqueConstraint("role_id", name="uq_discount_policies_role_id"),
        CheckConstraint(
            "max_discount_basis_points IS NULL OR "
            "(typeof(max_discount_basis_points) = 'integer' "
            "AND max_discount_basis_points BETWEEN 0 AND 10000)",
            name="ck_discount_policies_limit_basis_points",
        ),
        Index("ix_discount_policies_updated_by_user_id", "updated_by_user_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    role_id: Mapped[int] = mapped_column(ForeignKey("roles.id", ondelete="RESTRICT"))
    max_discount_basis_points: Mapped[int | None] = mapped_column(Integer, nullable=True)
    updated_by_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=True,
    )
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime(),
        nullable=False,
        default=lambda: datetime.now(UTC),
        onupdate=lambda: datetime.now(UTC),
        server_default=func.current_timestamp(),
    )
    role: Mapped[Role] = relationship()
    updated_by: Mapped[User | None] = relationship()


for operation in ("INSERT", "UPDATE OF role_id, max_discount_basis_points"):
    event.listen(
        DiscountPolicy.__table__,
        "after_create",
        DDL(
            f"""
            CREATE TRIGGER discount_policies_role_defaults_{operation.split()[0].lower()}
            BEFORE {operation} ON discount_policies
            FOR EACH ROW
            WHEN ((SELECT name FROM roles WHERE id=NEW.role_id)='Owner'
                  AND NEW.max_discount_basis_points IS NOT NULL)
              OR ((SELECT name FROM roles WHERE id=NEW.role_id)<>'Owner'
                  AND NEW.max_discount_basis_points IS NULL)
            BEGIN
                SELECT RAISE(ABORT, 'Owner discount policy must be unrestricted; other roles require a limit');
            END;
            """
        ),
    )


class Bill(Base):
    __tablename__ = "bills"
    __table_args__ = (
        UniqueConstraint("bill_uuid", name="uq_bills_bill_uuid"),
        UniqueConstraint("client_request_uuid", name="uq_bills_client_request_uuid"),
        CheckConstraint("length(bill_uuid) = 36", name="ck_bills_uuid_length"),
        CheckConstraint(
            "length(client_request_uuid) = 36",
            name="ck_bills_client_request_uuid_length",
        ),
        CheckConstraint(
            "length(request_fingerprint) = 64",
            name="ck_bills_request_fingerprint_length",
        ),
        CheckConstraint("bill_type IN ('counter', 'takeaway')", name="ck_bills_bill_type"),
        CheckConstraint("status IN ('draft', 'held', 'discarded')", name="ck_bills_status"),
        CheckConstraint(
            "(status = 'discarded' AND discarded_at IS NOT NULL) OR "
            "(status <> 'discarded' AND discarded_at IS NULL)",
            name="ck_bills_discarded_timestamp_consistent",
        ),
        CheckConstraint("version >= 1", name="ck_bills_version_positive"),
        CheckConstraint(
            "typeof(subtotal_paise) = 'integer' AND subtotal_paise >= 0",
            name="ck_bills_subtotal_integer_nonnegative",
        ),
        CheckConstraint(
            "typeof(discount_paise) = 'integer' AND discount_paise >= 0 "
            "AND discount_paise <= subtotal_paise",
            name="ck_bills_discount_within_subtotal",
        ),
        CheckConstraint(
            "typeof(final_total_paise) = 'integer' "
            "AND final_total_paise = subtotal_paise - discount_paise "
            "AND final_total_paise >= 0",
            name="ck_bills_total_consistent",
        ),
        CheckConstraint(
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
        Index("ix_bills_creator_status", "created_by_user_id", "status"),
        Index("ix_bills_business_day_status", "business_day_id", "status"),
        Index("ix_bills_shift_id", "shift_id"),
        Index("ix_bills_created_at", "created_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    bill_uuid: Mapped[str] = mapped_column(String(36), nullable=False)
    client_request_uuid: Mapped[str] = mapped_column(String(36), nullable=False)
    request_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    request_hash_version: Mapped[str] = mapped_column(String(32), nullable=False)
    created_by_user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    current_operator_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=True,
    )
    business_day_id: Mapped[int] = mapped_column(
        ForeignKey("business_days.id", ondelete="RESTRICT"),
        nullable=False,
    )
    shift_id: Mapped[int] = mapped_column(
        ForeignKey("shifts.id", ondelete="RESTRICT"),
        nullable=False,
    )
    bill_type: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="draft", server_default=text("'draft'")
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default=text("1"))
    subtotal_paise: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default=text("0"))
    discount_paise: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default=text("0"))
    final_total_paise: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default=text("0"))
    discount_input_type: Mapped[str | None] = mapped_column(String(16), nullable=True)
    discount_input_value: Mapped[int | None] = mapped_column(Integer, nullable=True)
    discount_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    discount_actor_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=True
    )
    discount_approver_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=True
    )
    discount_approved_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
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
    finalized_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    discarded_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)

    creator: Mapped[User] = relationship(foreign_keys=[created_by_user_id])
    current_operator: Mapped[User | None] = relationship(foreign_keys=[current_operator_user_id])
    business_day: Mapped[BusinessDay] = relationship()
    shift: Mapped[Shift] = relationship()
    discount_actor: Mapped[User | None] = relationship(foreign_keys=[discount_actor_user_id])
    discount_approver: Mapped[User | None] = relationship(foreign_keys=[discount_approver_user_id])
    items: Mapped[list[BillItem]] = relationship(
        back_populates="bill",
        order_by="BillItem.line_number",
        passive_deletes="all",
    )
    events: Mapped[list[BillEvent]] = relationship(
        back_populates="bill",
        order_by="BillEvent.event_sequence",
        passive_deletes="all",
    )
    print_attempts: Mapped[list[BillPrintAttempt]] = relationship(
        back_populates="bill",
        order_by="BillPrintAttempt.attempt_number",
        passive_deletes="all",
    )
    invoice: Mapped[Invoice | None] = relationship(
        back_populates="bill",
        uselist=False,
        passive_deletes="all",
    )

    @property
    def lifecycle_status(self) -> str:
        """Expose completed sales as finalized while retaining the legacy status enum."""
        return "finalized" if self.finalized_at is not None else self.status


class BillItem(Base):
    __tablename__ = "bill_items"
    __table_args__ = (
        UniqueConstraint("bill_id", "line_number", name="uq_bill_items_bill_line"),
        CheckConstraint("line_number > 0", name="ck_bill_items_line_number_positive"),
        CheckConstraint(
            "typeof(quantity) = 'integer' AND quantity > 0",
            name="ck_bill_items_quantity_positive_integer",
        ),
        CheckConstraint(
            "typeof(unit_price_paise) = 'integer' AND unit_price_paise >= 0",
            name="ck_bill_items_unit_price_nonnegative",
        ),
        CheckConstraint(
            "typeof(line_total_paise) = 'integer' AND line_total_paise >= 0 "
            "AND line_total_paise = quantity * unit_price_paise",
            name="ck_bill_items_line_total_consistent",
        ),
        CheckConstraint(
            "length(trim(product_code_snapshot)) > 0",
            name="ck_bill_items_product_code_snapshot_nonempty",
        ),
        CheckConstraint(
            "length(trim(product_name_snapshot)) > 0",
            name="ck_bill_items_product_name_snapshot_nonempty",
        ),
        Index("ix_bill_items_product_id", "product_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    bill_id: Mapped[int] = mapped_column(ForeignKey("bills.id", ondelete="RESTRICT"), nullable=False)
    line_number: Mapped[int] = mapped_column(Integer, nullable=False)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id", ondelete="RESTRICT"), nullable=False)
    product_code_snapshot: Mapped[str] = mapped_column(String(32), nullable=False)
    product_name_snapshot: Mapped[str] = mapped_column(String(120), nullable=False)
    product_name_ta_snapshot: Mapped[str | None] = mapped_column(String(120), nullable=True)
    unit_price_paise: Mapped[int] = mapped_column(Integer, nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    line_total_paise: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), nullable=False, default=lambda: datetime.now(UTC), server_default=func.current_timestamp()
    )
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), nullable=False, default=lambda: datetime.now(UTC), onupdate=lambda: datetime.now(UTC), server_default=func.current_timestamp()
    )

    bill: Mapped[Bill] = relationship(back_populates="items")
    product: Mapped[Product] = relationship()

    @property
    def is_unavailable(self) -> bool:
        """Current catalog state; persisted snapshots are never rewritten implicitly."""
        return not (self.product.is_active and self.product.is_available and self.product.category.is_active)


class BillEvent(Base):
    __tablename__ = "bill_events"
    __table_args__ = (
        UniqueConstraint("bill_id", "event_sequence", name="uq_bill_events_sequence"),
        CheckConstraint("event_sequence > 0", name="ck_bill_events_sequence_positive"),
        CheckConstraint("length(trim(event_type)) > 0", name="ck_bill_events_event_type_nonempty"),
        CheckConstraint("length(hash_version) > 0", name="ck_bill_events_hash_version_nonempty"),
        Index("ix_bill_events_bill_created", "bill_id", "created_at"),
        Index("ix_bill_events_actor_user_id", "actor_user_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    bill_id: Mapped[int] = mapped_column(ForeignKey("bills.id", ondelete="RESTRICT"), nullable=False)
    event_sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    bill_version: Mapped[int] = mapped_column(Integer, nullable=False)
    event_type: Mapped[str] = mapped_column(String(40), nullable=False)
    actor_user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    event_data: Mapped[str] = mapped_column(Text, nullable=False)
    hash_version: Mapped[str] = mapped_column(String(32), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), nullable=False, default=lambda: datetime.now(UTC), server_default=func.current_timestamp()
    )

    bill: Mapped[Bill] = relationship(back_populates="events")
    actor: Mapped[User] = relationship()


class BillPrintAttempt(Base):
    """Durable intent to print a draft; one record is written before spooling."""

    __tablename__ = "bill_print_attempts"
    __table_args__ = (
        UniqueConstraint("bill_id", "attempt_number", name="uq_bill_print_attempt_number"),
        CheckConstraint("attempt_number > 0", name="ck_bill_print_attempt_number_positive"),
        CheckConstraint("bill_version > 0", name="ck_bill_print_attempt_version_positive"),
        CheckConstraint(
            "(attempt_number = 1 AND is_reprint = 0) OR "
            "(attempt_number > 1 AND is_reprint = 1)",
            name="ck_bill_print_attempt_reprint_consistent",
        ),
        CheckConstraint("length(trim(printer_name)) > 0", name="ck_bill_print_printer_nonempty"),
        Index("ix_bill_print_attempts_created_at", "created_at"),
        Index("ix_bill_print_attempts_actor_user_id", "actor_user_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    bill_id: Mapped[int] = mapped_column(ForeignKey("bills.id", ondelete="RESTRICT"), nullable=False)
    actor_user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    attempt_number: Mapped[int] = mapped_column(Integer, nullable=False)
    bill_version: Mapped[int] = mapped_column(Integer, nullable=False)
    is_reprint: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=text("0"))
    printer_name: Mapped[str] = mapped_column(String(256), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), nullable=False, default=lambda: datetime.now(UTC), server_default=func.current_timestamp()
    )

    bill: Mapped[Bill] = relationship(back_populates="print_attempts")
    actor: Mapped[User] = relationship()


for operation in ("UPDATE", "DELETE"):
    event.listen(
        BillPrintAttempt.__table__,
        "after_create",
        DDL(
            f"""
            CREATE TRIGGER bill_print_attempts_no_{operation.lower()}
            BEFORE {operation} ON bill_print_attempts
            FOR EACH ROW BEGIN
                SELECT RAISE(ABORT, 'bill print attempts are append-only');
            END;
            """
        ),
    )


event.listen(
    BillEvent.__table__,
    "after_create",
    DDL(
        """
        CREATE TRIGGER bill_events_no_update
        BEFORE UPDATE ON bill_events
        FOR EACH ROW BEGIN
            SELECT RAISE(ABORT, 'bill events are append-only');
        END;
        """
    ),
)
event.listen(
    BillEvent.__table__,
    "after_create",
    DDL(
        """
        CREATE TRIGGER bill_events_no_delete
        BEFORE DELETE ON bill_events
        FOR EACH ROW BEGIN
            SELECT RAISE(ABORT, 'bill events are append-only');
        END;
        """
    ),
)
event.listen(
    Bill.__table__,
    "after_create",
    DDL(
        """
        CREATE TRIGGER bills_no_delete
        BEFORE DELETE ON bills
        FOR EACH ROW BEGIN
            SELECT RAISE(ABORT, 'bills cannot be deleted; discard the draft');
        END;
        """
    ),
)
event.listen(
    Bill.__table__,
    "after_create",
    DDL(
        """
        CREATE TRIGGER bills_context_valid_on_insert
        BEFORE INSERT ON bills
        FOR EACH ROW
        WHEN NOT EXISTS (
            SELECT 1 FROM business_days AS d
            JOIN shifts AS s ON s.business_day_id = d.id
            WHERE d.id = NEW.business_day_id AND d.status = 'open'
              AND s.id = NEW.shift_id AND s.status = 'open'
              AND s.user_id = NEW.created_by_user_id
        ) OR NEW.status <> 'draft'
        BEGIN
            SELECT RAISE(ABORT, 'bill requires creator open shift on active business day');
        END;
        """
    ),
)
event.listen(
    Bill.__table__,
    "after_create",
    DDL(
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
    ),
)
event.listen(
    Bill.__table__,
    "after_create",
    DDL(
        """
        CREATE TRIGGER bills_status_transition
        BEFORE UPDATE OF status ON bills
        FOR EACH ROW
        WHEN OLD.status <> NEW.status AND NOT (
            (OLD.status = 'draft' AND NEW.status IN ('held', 'discarded'))
            OR (OLD.status = 'held' AND NEW.status IN ('draft', 'discarded'))
        )
        BEGIN
            SELECT RAISE(ABORT, 'invalid bill status transition');
        END;
        """
    ),
)
event.listen(
    Bill.__table__,
    "after_create",
    DDL(
        """
        CREATE TRIGGER bills_discarded_immutable
        BEFORE UPDATE ON bills
        FOR EACH ROW WHEN OLD.status = 'discarded'
        BEGIN
            SELECT RAISE(ABORT, 'discarded bills are immutable');
        END;
        """
    ),
)
event.listen(
    BillItem.__table__,
    "after_create",
    DDL(
        """
        CREATE TRIGGER bill_items_insert_guard
        BEFORE INSERT ON bill_items
        FOR EACH ROW
        WHEN NOT EXISTS (
            SELECT 1 FROM bills WHERE id=NEW.bill_id AND status='draft'
        ) OR NOT EXISTS (
            SELECT 1 FROM products AS p
            JOIN categories AS c ON c.id=p.category_id
            WHERE p.id=NEW.product_id AND p.is_active=1 AND p.is_available=1
              AND c.is_active=1
        ) OR NEW.quantity > COALESCE(
            (SELECT max_quantity_per_line FROM billing_settings WHERE id=1), 99
        )
        BEGIN
            SELECT RAISE(ABORT, 'bill item requires a draft, available product and valid quantity');
        END;
        """
    ),
)
event.listen(
    BillItem.__table__,
    "after_create",
    DDL(
        """
        CREATE TRIGGER bill_items_update_guard
        BEFORE UPDATE ON bill_items
        FOR EACH ROW
        WHEN NEW.bill_id IS NOT OLD.bill_id
          OR NEW.line_number IS NOT OLD.line_number
          OR NEW.product_id IS NOT OLD.product_id
          OR NEW.product_code_snapshot IS NOT OLD.product_code_snapshot
          OR NEW.product_name_snapshot IS NOT OLD.product_name_snapshot
          OR NEW.product_name_ta_snapshot IS NOT OLD.product_name_ta_snapshot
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
    ),
)
event.listen(
    BillItem.__table__,
    "after_create",
    DDL(
        """
        CREATE TRIGGER bill_items_delete_guard
        BEFORE DELETE ON bill_items
        FOR EACH ROW
        WHEN NOT EXISTS (
            SELECT 1 FROM bills WHERE id=OLD.bill_id AND status='draft'
        )
        BEGIN
            SELECT RAISE(ABORT, 'bill items can only be removed from a draft');
        END;
        """
    ),
)
event.listen(
    BillEvent.__table__,
    "after_create",
    DDL(
        """
        CREATE TRIGGER business_days_close_requires_no_open_shifts_or_held_bills
        BEFORE UPDATE OF status ON business_days
        FOR EACH ROW
        WHEN OLD.status='open' AND NEW.status='closed' AND (
            EXISTS (SELECT 1 FROM shifts WHERE business_day_id=OLD.id AND status='open')
            OR EXISTS (
                SELECT 1 FROM bills AS b
                WHERE b.business_day_id=OLD.id AND b.status IN ('draft', 'held')
                  AND NOT EXISTS (SELECT 1 FROM invoices AS i WHERE i.bill_id=b.id)
            )
            OR EXISTS (
                SELECT 1 FROM cancellation_requests AS c
                JOIN invoices AS i ON i.id=c.invoice_id
                WHERE i.business_day_id=OLD.id AND c.status='pending'
            )
        )
        BEGIN
            SELECT RAISE(ABORT, 'business day cannot close while shifts or active bills remain');
        END;
        """
    ),
)
