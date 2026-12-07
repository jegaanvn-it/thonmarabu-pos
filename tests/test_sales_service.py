from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from app import models
from app.services import (
    billing_service,
    business_day_service,
    credential_security,
    financial_integrity_service,
    refund_service,
    sales_report_service,
    sales_service,
    shift_service,
)

NOW = datetime(2026, 11, 30, 12, tzinfo=UTC)


def _user(session, *, code: str, role_name: str) -> models.User:
    role = session.scalar(select(models.Role).where(models.Role.name == role_name))
    assert role is not None
    user = models.User(
        user_code=code,
        name=f"{role_name} {code}",
        password_hash=credential_security.hash_password("Safe-test-password-123!"),
        role=role,
        joining_date=date(2026, 1, 1),
        is_active=True,
        must_change_password=False,
    )
    session.add(user)
    session.commit()
    session.refresh(user)
    return user


def _setup(stage5_session, *, owner_opening_cash: int = 0):
    for role_name, maximum in (("Cashier", 500), ("In-charge", 1000), ("Owner", None)):
        role = stage5_session.scalar(select(models.Role).where(models.Role.name == role_name))
        stage5_session.add(
            models.DiscountPolicy(role_id=role.id, max_discount_basis_points=maximum)
        )
    stage5_session.add(models.BillingSettings(id=1, max_quantity_per_line=99))
    stage5_session.commit()
    owner = _user(stage5_session, code="OWNER001", role_name="Owner")
    cashier = _user(stage5_session, code="CASH001", role_name="Cashier")
    business_day_service.open_business_day(stage5_session, actor=owner, now=NOW)
    shift_service.open_shift(
        stage5_session,
        actor=cashier,
        opening_cash_paise=0,
        now=NOW,
    )
    if owner_opening_cash:
        shift_service.open_shift(
            stage5_session,
            actor=owner,
            opening_cash_paise=owner_opening_cash,
            now=NOW,
        )
    category = models.Category(name="Meals")
    product = models.Product(
        product_code="DISH0001",
        name_en="Idli",
        category=category,
        food_type="veg",
        current_price_paise=10_000,
        is_active=True,
        is_available=True,
    )
    stage5_session.add(product)
    stage5_session.commit()
    bill_id = billing_service.create_bill(
        stage5_session,
        actor=cashier,
        client_request_uuid=uuid4(),
        bill_type="counter",
        initial_items=[{"product_id": product.id, "quantity": 1}],
        now=NOW,
    )
    bill = billing_service.get_bill(stage5_session, actor=cashier, bill_id=bill_id)
    return owner, cashier, product, bill


def _cash_payment(amount: int = 10_000) -> list[dict]:
    return [{"method": "cash", "amount_paise": amount, "tendered_paise": amount + 500}]


def test_finalization_is_atomic_idempotent_and_snapshots_split_payments(stage5_session):
    _owner, cashier, _product, bill = _setup(stage5_session)

    with pytest.raises(sales_service.FinalizationError, match="equal the final total"):
        sales_service.finalize_bill(
            stage5_session,
            actor=cashier,
            bill_id=bill.id,
            expected_version=bill.version,
            idempotency_key="final-001",
            payments=_cash_payment(9_000),
            now=NOW,
        )
    assert stage5_session.scalar(select(models.Invoice.id)) is None
    assert stage5_session.scalar(select(models.InvoiceCounter.financial_year)) is None
    assert stage5_session.scalar(select(models.FinancialChainEntry.id)) is None

    payments = [
        {"method": "cash", "amount_paise": 5_000, "tendered_paise": 6_000},
        {"method": "upi", "amount_paise": 5_000, "manual_confirmation": True, "reference": "UPI-123"},
    ]
    invoice_id = sales_service.finalize_bill(
        stage5_session,
        actor=cashier,
        bill_id=bill.id,
        expected_version=bill.version,
        idempotency_key="final-001",
        payments=payments,
        now=NOW,
    )
    invoice = stage5_session.get(models.Invoice, invoice_id)
    assert invoice.invoice_number == "TM/26-27/000001"
    assert invoice.daily_token == 1
    assert invoice.calculation_version == "v1_no_tax"
    assert invoice.receipt_label == "SALES RECEIPT — NOT A TAX INVOICE"
    stage5_session.refresh(bill)
    assert bill.finalized_at == NOW
    assert bill.lifecycle_status == "finalized"
    assert invoice.items[0].product_name_snapshot == "Idli"
    assert invoice.items[0].category_name_snapshot == "Meals"
    assert sum(payment.amount_paise for payment in invoice.payments) == invoice.final_total_paise
    assert financial_integrity_service.verify_chain(stage5_session) is None

    retry_id = sales_service.finalize_bill(
        stage5_session,
        actor=cashier,
        bill_id=bill.id,
        expected_version=bill.version,
        idempotency_key="final-001",
        payments=payments,
        now=NOW,
    )
    assert retry_id == invoice_id
    assert stage5_session.scalar(select(models.Invoice.id).where(models.Invoice.bill_id == bill.id)) == invoice_id
    report = sales_report_service.get_sales_report(
        stage5_session,
        actor=_owner,
        start_date=date(2026, 11, 30),
        end_date=date(2026, 11, 30),
    )
    assert report["payment_breakdown_paise"] == {"cash": 5_000, "upi": 5_000, "card": 0}

    with pytest.raises(IntegrityError, match="invoices are immutable"):
        stage5_session.execute(
            text("UPDATE invoices SET final_total_paise=0 WHERE id=:id"), {"id": invoice_id}
        )
    stage5_session.rollback()
    with pytest.raises(IntegrityError, match="finalized bill snapshots are immutable"):
        stage5_session.execute(
            text("UPDATE bills SET final_total_paise=1 WHERE id=:id"), {"id": bill.id}
        )
    stage5_session.rollback()


def test_financial_year_uses_finalization_timestamp_in_ist():
    before_boundary = datetime(2027, 3, 31, 18, 29, 59, tzinfo=UTC)
    at_boundary = datetime(2027, 3, 31, 18, 30, tzinfo=UTC)
    assert sales_service.financial_year_for(before_boundary) == "26-27"
    assert sales_service.financial_year_for(at_boundary) == "27-28"
    with pytest.raises(ValueError, match="timezone-aware"):
        sales_service.financial_year_for(datetime(2027, 4, 1))


def test_refund_requires_reason_shift_and_never_exceeds_sale(stage5_session):
    owner, cashier, _product, bill = _setup(stage5_session, owner_opening_cash=15_000)
    invoice_id = sales_service.finalize_bill(
        stage5_session,
        actor=cashier,
        bill_id=bill.id,
        expected_version=bill.version,
        idempotency_key="final-refund",
        payments=_cash_payment(),
        now=NOW,
    )
    first_id = refund_service.record_refund(
        stage5_session,
        actor=owner,
        invoice_id=invoice_id,
        amount_paise=3_000,
        method="cash",
        reason="Guest returned food",
        idempotency_key="refund-1",
        now=NOW,
    )
    retry_id = refund_service.record_refund(
        stage5_session,
        actor=owner,
        invoice_id=invoice_id,
        amount_paise=3_000,
        method="cash",
        reason="Guest returned food",
        idempotency_key="refund-1",
        now=NOW,
    )
    assert retry_id == first_id
    with pytest.raises(refund_service.RefundError, match="exceeds"):
        refund_service.record_refund(
            stage5_session,
            actor=owner,
            invoice_id=invoice_id,
            amount_paise=7_001,
            method="cash",
            reason="Too much",
            idempotency_key="refund-2",
            now=NOW,
        )
    assert financial_integrity_service.verify_chain(stage5_session) is None
    assert stage5_session.scalar(select(models.Refund).where(models.Refund.id == first_id)).shift_id == (
        stage5_session.scalar(
            select(models.Shift.id).where(
                models.Shift.user_id == owner.id,
                models.Shift.status == "open",
            )
        )
    )


def test_pending_cancellation_blocks_day_close_then_void_refunds_in_open_shift(stage5_session):
    owner, cashier, _product, bill = _setup(stage5_session, owner_opening_cash=15_000)
    invoice_id = sales_service.finalize_bill(
        stage5_session,
        actor=cashier,
        bill_id=bill.id,
        expected_version=bill.version,
        idempotency_key="final-void",
        payments=_cash_payment(),
        now=NOW,
    )
    request_id = refund_service.request_cancellation(
        stage5_session,
        actor=cashier,
        invoice_id=invoice_id,
        reason="Wrong table order",
        now=NOW,
    )
    cashier_shift = stage5_session.scalar(
        select(models.Shift).where(models.Shift.user_id == cashier.id, models.Shift.status == "open")
    )
    owner_shift = stage5_session.scalar(
        select(models.Shift).where(models.Shift.user_id == owner.id, models.Shift.status == "open")
    )
    assert cashier_shift is not None and owner_shift is not None
    shift_service.close_shift(
        stage5_session,
        actor=cashier,
        shift_id=cashier_shift.id,
        counted_cash_paise=10_000,
        now=NOW + timedelta(minutes=1),
    )
    shift_service.close_shift(
        stage5_session,
        actor=owner,
        shift_id=owner_shift.id,
        counted_cash_paise=15_000,
        now=NOW + timedelta(minutes=1),
    )
    with pytest.raises(
        business_day_service.PendingCancellationRequestsPreventBusinessDayCloseError
    ):
        business_day_service.close_business_day(stage5_session, actor=owner, now=NOW + timedelta(minutes=2))

    shift_service.open_shift(
        stage5_session,
        actor=owner,
        opening_cash_paise=15_000,
        now=NOW + timedelta(minutes=3),
    )
    refund_service.decide_cancellation(
        stage5_session,
        actor=owner,
        request_id=request_id,
        approve=True,
        reason="Confirmed duplicate order",
        now=NOW + timedelta(minutes=4),
    )
    active_owner_shift = stage5_session.scalar(
        select(models.Shift).where(models.Shift.user_id == owner.id, models.Shift.status == "open")
    )
    assert active_owner_shift is not None
    shift_service.close_shift(
        stage5_session,
        actor=owner,
        shift_id=active_owner_shift.id,
        counted_cash_paise=5_000,
        now=NOW + timedelta(minutes=5),
    )
    business_day_service.close_business_day(
        stage5_session,
        actor=owner,
        now=NOW + timedelta(minutes=6),
    )
    assert stage5_session.scalar(
        select(models.CancellationRequest.status).where(models.CancellationRequest.id == request_id)
    ) == "approved"
    assert stage5_session.scalar(
        select(models.Refund.amount_paise).where(models.Refund.invoice_id == invoice_id)
    ) == 10_000
    assert stage5_session.scalar(select(models.DayClosingSnapshot.id)) is not None
    assert financial_integrity_service.verify_chain(stage5_session) is None
