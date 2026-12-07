from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime
from threading import Barrier
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool

from app import models
from app.core.canonical_hash import canonical_hash, canonical_json
from app.database.sqlite_pragmas import configure_sqlite_engine
from app.services import (
    audit_service,
    auth_service,
    billing_service,
    business_day_service,
    credential_security,
    shift_service,
)
from app.services.billing_errors import (
    BillingValidationError,
    DiscountApprovalRequiredError,
    DiscountValidationError,
    IdempotencyConflictError,
    ProductUnavailableError,
    StaleBillVersionError,
)
from app.services.permissions import AuthorizationError

NOW = datetime(2026, 11, 30, 12, tzinfo=UTC)
PASSWORD = "Correct Horse Battery 42!"


def _user(session, *, code: str, role_name: str) -> models.User:
    role = session.scalar(select(models.Role).where(models.Role.name == role_name))
    assert role is not None
    user = models.User(
        user_code=code,
        name=f"{role_name} {code}",
        password_hash=credential_security.hash_password(PASSWORD),
        role=role,
        joining_date=date(2026, 1, 1),
        is_active=True,
        must_change_password=False,
    )
    session.add(user)
    session.commit()
    session.refresh(user)
    return user


def _billing_setup(session):
    session.add(models.BillingSettings(id=1, max_quantity_per_line=99))
    for role_name, maximum in (("Cashier", 500), ("In-charge", 1000), ("Owner", None)):
        role = session.scalar(select(models.Role).where(models.Role.name == role_name))
        assert role is not None
        session.add(
            models.DiscountPolicy(
                role_id=role.id,
                max_discount_basis_points=maximum,
            )
        )
    session.commit()


def _product(session, *, code: str = "DISH0001", price: int = 10000) -> models.Product:
    category = models.Category(name=f"Meals {code}")
    product = models.Product(
        product_code=code,
        name_en=f"Dish {code}",
        category=category,
        food_type="veg",
        current_price_paise=price,
        is_active=True,
        is_available=True,
    )
    session.add(product)
    session.commit()
    session.refresh(product)
    return product


def _open_day_and_shift(session, *, owner: models.User, cashier: models.User) -> int:
    business_day_service.open_business_day(session, actor=owner, now=NOW)
    return shift_service.open_shift(
        session,
        actor=cashier,
        opening_cash_paise=0,
        now=NOW,
    )


def _prepare(session, *, with_in_charge: bool = False):
    _billing_setup(session)
    owner = _user(session, code="OWNER001", role_name="Owner")
    cashier = _user(session, code="CASH001", role_name="Cashier")
    in_charge = (
        _user(session, code="INCH001", role_name="In-charge")
        if with_in_charge
        else None
    )
    _open_day_and_shift(session, owner=owner, cashier=cashier)
    product = _product(session)
    return owner, cashier, in_charge, product


def _create_bill(session, *, actor: models.User, product: models.Product, quantity: int = 1):
    bill_id = billing_service.create_bill(
        session,
        actor=actor,
        client_request_uuid=uuid4(),
        bill_type="counter",
        initial_items=[{"product_id": product.id, "quantity": quantity}],
        now=NOW,
    )
    return session.get(models.Bill, bill_id)


def _auth_session(session, user: models.User):
    return auth_service.login(
        session,
        user_code=user.user_code,
        password=PASSWORD,
        now=NOW,
    )


def test_creation_idempotency_snapshots_item_updates_and_removal(stage5_session):
    _owner, cashier, _in_charge, product = _prepare(stage5_session)
    client_uuid = uuid4()
    request = {
        "session": stage5_session,
        "actor": cashier,
        "client_request_uuid": client_uuid,
        "bill_type": "counter",
        "initial_items": [{"product_id": product.id, "quantity": 2}],
        "now": NOW,
    }

    bill_id = billing_service.create_bill(**request)
    assert billing_service.create_bill(**request) == bill_id
    bill = billing_service.get_bill(stage5_session, actor=cashier, bill_id=bill_id)
    assert bill.status == "draft"
    assert bill.bill_type == "counter"
    assert bill.version == 1
    assert bill.subtotal_paise == 20000
    assert bill.discount_paise == 0
    assert bill.final_total_paise == 20000
    assert len(bill.items) == 1
    line = bill.items[0]
    assert (line.product_code_snapshot, line.product_name_snapshot) == (
        product.product_code,
        product.name_en,
    )
    assert line.unit_price_paise == 10000
    assert line.quantity == 2
    assert line.line_total_paise == 20000

    product.current_price_paise = 12345
    stage5_session.commit()
    assert bill.items[0].unit_price_paise == 10000

    with pytest.raises(IdempotencyConflictError):
        billing_service.create_bill(
            stage5_session,
            actor=cashier,
            client_request_uuid=client_uuid,
            bill_type="takeaway",
            initial_items=[{"product_id": product.id, "quantity": 2}],
            now=NOW,
        )
    other_cashier = _user(stage5_session, code="CASH002", role_name="Cashier")
    with pytest.raises(IdempotencyConflictError):
        billing_service.create_bill(
            stage5_session,
            actor=other_cashier,
            client_request_uuid=client_uuid,
            bill_type="counter",
            initial_items=[{"product_id": product.id, "quantity": 2}],
            now=NOW,
        )

    billing_service.update_item_quantity(
        stage5_session,
        actor=cashier,
        bill_id=bill_id,
        item_id=line.id,
        expected_version=1,
        quantity=3,
        now=NOW,
    )
    assert bill.version == 2
    assert bill.subtotal_paise == 30000
    assert bill.items[0].unit_price_paise == 10000

    billing_service.remove_item(
        stage5_session,
        actor=cashier,
        bill_id=bill_id,
        item_id=line.id,
        expected_version=2,
        now=NOW,
    )
    assert bill.subtotal_paise == 0
    assert bill.final_total_paise == 0
    assert bill.items == []
    assert [event.event_type for event in bill.events] == [
        "bill_created",
        "item_added",
        "quantity_changed",
        "item_removed",
    ]


def test_quantity_validation_unavailable_snapshot_and_version(stage5_session):
    _owner, cashier, _in_charge, product = _prepare(stage5_session)
    bill = _create_bill(stage5_session, actor=cashier, product=product)
    line = bill.items[0]

    with pytest.raises(BillingValidationError):
        billing_service.update_item_quantity(
            stage5_session,
            actor=cashier,
            bill_id=bill.id,
            item_id=line.id,
            expected_version=1,
            quantity=0,
            now=NOW,
        )
    with pytest.raises(BillingValidationError):
        billing_service.update_item_quantity(
            stage5_session,
            actor=cashier,
            bill_id=bill.id,
            item_id=line.id,
            expected_version=1,
            quantity=100,
            now=NOW,
        )

    product.is_available = False
    stage5_session.commit()
    refreshed = billing_service.get_bill(
        stage5_session,
        actor=cashier,
        bill_id=bill.id,
    )
    assert len(refreshed.items) == 1
    assert refreshed.items[0].is_unavailable is True
    assert refreshed.items[0].unit_price_paise == 10000
    with pytest.raises(ProductUnavailableError):
        billing_service.add_item(
            stage5_session,
            actor=cashier,
            bill_id=bill.id,
            expected_version=1,
            product_id=product.id,
            quantity=1,
            now=NOW,
        )

    with pytest.raises(StaleBillVersionError):
        billing_service.update_item_quantity(
            stage5_session,
            actor=cashier,
            bill_id=bill.id,
            item_id=line.id,
            expected_version=0,
            quantity=2,
            now=NOW,
        )


def test_bill_creation_requires_the_actors_open_shift(stage5_session):
    _prepare(stage5_session)
    other_cashier = _user(stage5_session, code="CASH002", role_name="Cashier")
    with pytest.raises(BillingValidationError, match="open a shift"):
        billing_service.create_bill(
            stage5_session,
            actor=other_cashier,
            client_request_uuid=uuid4(),
            bill_type="counter",
            now=NOW,
        )


def test_discount_role_limits_fixed_normalization_and_higher_role_pin(stage5_session):
    owner, cashier, in_charge, product = _prepare(
        stage5_session,
        with_in_charge=True,
    )
    assert in_charge is not None
    bill = _create_bill(stage5_session, actor=cashier, product=product)
    billing_service.set_discount(
        stage5_session,
        actor=cashier,
        bill_id=bill.id,
        expected_version=1,
        discount_type="percentage",
        discount_value=500,
        reason="Cashier allowed limit",
        now=NOW,
    )
    assert bill.discount_paise == 500
    assert bill.final_total_paise == 9500
    assert bill.discount_approver_user_id is None

    with pytest.raises(BillingValidationError):
        billing_service.set_discount(
            stage5_session,
            actor=cashier,
            bill_id=bill.id,
            expected_version=2,
            discount_type="percentage",
            discount_value=500,
            reason=" ",
            now=NOW,
        )
    with pytest.raises(DiscountApprovalRequiredError):
        billing_service.set_discount(
            stage5_session,
            actor=cashier,
            bill_id=bill.id,
            expected_version=2,
            discount_type="fixed",
            discount_value=600,
            reason="Above the cashier limit",
            now=NOW,
        )

    in_charge_auth = _auth_session(stage5_session, in_charge)
    auth_service.set_pin(stage5_session, in_charge_auth, pin="123456", now=NOW)
    billing_service.set_discount(
        stage5_session,
        actor=cashier,
        bill_id=bill.id,
        expected_version=2,
        discount_type="fixed",
        discount_value=600,
        reason="Manager approved fixed amount",
        approver_session=in_charge_auth,
        approver_pin="123456",
        now=NOW,
    )
    assert bill.discount_paise == 600
    assert bill.discount_input_type == "fixed"
    assert bill.discount_approver_user_id == in_charge.id
    assert bill.discount_approved_at == NOW
    assert stage5_session.scalar(
        select(models.AuditLog).where(models.AuditLog.action == "bill_discount_approved")
    ) is not None

    shift_service.open_shift(
        stage5_session,
        actor=in_charge,
        opening_cash_paise=0,
        now=NOW,
    )
    in_charge_bill = _create_bill(
        stage5_session,
        actor=in_charge,
        product=product,
    )
    billing_service.set_discount(
        stage5_session,
        actor=in_charge,
        bill_id=in_charge_bill.id,
        expected_version=1,
        discount_type="percentage",
        discount_value=1000,
        reason="In-charge allowed limit",
        now=NOW,
    )
    assert in_charge_bill.discount_paise == 1000
    assert in_charge_bill.final_total_paise == 9000

    shift_service.open_shift(
        stage5_session,
        actor=owner,
        opening_cash_paise=0,
        now=NOW,
    )
    owner_bill = _create_bill(stage5_session, actor=owner, product=product)
    billing_service.set_discount(
        stage5_session,
        actor=owner,
        bill_id=owner_bill.id,
        expected_version=1,
        discount_type="percentage",
        discount_value=10000,
        reason="Owner-approved full discount",
        now=NOW,
    )
    assert owner_bill.discount_paise == owner_bill.subtotal_paise
    assert owner_bill.final_total_paise == 0


def test_discount_cannot_exceed_subtotal_and_is_revalidated_after_quantity_change(stage5_session):
    _owner, cashier, _in_charge, product = _prepare(stage5_session)
    bill = _create_bill(stage5_session, actor=cashier, product=product, quantity=2)
    with pytest.raises(DiscountValidationError):
        billing_service.set_discount(
            stage5_session,
            actor=cashier,
            bill_id=bill.id,
            expected_version=1,
            discount_type="fixed",
            discount_value=bill.subtotal_paise + 1,
            reason="Must be rejected",
            now=NOW,
        )

    billing_service.set_discount(
        stage5_session,
        actor=cashier,
        bill_id=bill.id,
        expected_version=1,
        discount_type="fixed",
        discount_value=600,
        reason="Within five percent at current subtotal",
        now=NOW,
    )
    with pytest.raises(DiscountApprovalRequiredError):
        billing_service.update_item_quantity(
            stage5_session,
            actor=cashier,
            bill_id=bill.id,
            item_id=bill.items[0].id,
            expected_version=2,
            quantity=1,
            now=NOW,
        )
    assert bill.version == 2
    assert bill.items[0].quantity == 2
    assert bill.subtotal_paise == 20000
    assert bill.discount_paise == 600


def test_approved_percentage_remains_valid_after_item_addition(stage5_session):
    _owner, cashier, in_charge, product = _prepare(
        stage5_session,
        with_in_charge=True,
    )
    assert in_charge is not None
    bill = _create_bill(stage5_session, actor=cashier, product=product)
    in_charge_auth = _auth_session(stage5_session, in_charge)
    auth_service.set_pin(stage5_session, in_charge_auth, pin="123456", now=NOW)
    billing_service.set_discount(
        stage5_session,
        actor=cashier,
        bill_id=bill.id,
        expected_version=1,
        discount_type="percentage",
        discount_value=600,
        reason="Six percent with In-charge approval",
        approver_session=in_charge_auth,
        approver_pin="123456",
        now=NOW,
    )

    billing_service.add_item(
        stage5_session,
        actor=cashier,
        bill_id=bill.id,
        expected_version=2,
        product_id=product.id,
        quantity=1,
        now=NOW,
    )
    assert bill.subtotal_paise == 20000
    assert bill.discount_paise == 1200
    assert bill.discount_approver_user_id == in_charge.id
    assert bill.discount_approved_at == NOW
    assert bill.version == 3


@pytest.mark.parametrize("change_kind", ["remove", "quantity"])
def test_approved_fixed_discount_is_revalidated_after_subtotal_reduction(
    stage5_session, change_kind
):
    _owner, cashier, in_charge, product = _prepare(
        stage5_session,
        with_in_charge=True,
    )
    assert in_charge is not None
    second_product = _product(stage5_session, code="DISH0002")
    initial_items = (
        [
            {"product_id": product.id, "quantity": 1},
            {"product_id": second_product.id, "quantity": 1},
        ]
        if change_kind == "remove"
        else [{"product_id": product.id, "quantity": 2}]
    )
    bill_id = billing_service.create_bill(
        stage5_session,
        actor=cashier,
        client_request_uuid=uuid4(),
        bill_type="counter",
        initial_items=initial_items,
        now=NOW,
    )
    bill = stage5_session.get(models.Bill, bill_id)
    assert bill is not None
    approver_session = _auth_session(stage5_session, in_charge)
    auth_service.set_pin(stage5_session, approver_session, pin="123456", now=NOW)
    billing_service.set_discount(
        stage5_session,
        actor=cashier,
        bill_id=bill.id,
        expected_version=1,
        discount_type="fixed",
        discount_value=1200,
        reason="Six percent approved by In-charge",
        approver_session=approver_session,
        approver_pin="123456",
        now=NOW,
    )
    target = bill.items[-1]

    with pytest.raises(DiscountApprovalRequiredError):
        if change_kind == "remove":
            billing_service.remove_item(
                stage5_session,
                actor=cashier,
                bill_id=bill.id,
                item_id=target.id,
                expected_version=2,
                now=NOW,
            )
        else:
            billing_service.update_item_quantity(
                stage5_session,
                actor=cashier,
                bill_id=bill.id,
                item_id=target.id,
                expected_version=2,
                quantity=1,
                now=NOW,
            )

    stage5_session.refresh(bill)
    assert bill.version == 2
    assert bill.subtotal_paise == 20000
    assert bill.discount_paise == 1200
    assert bill.discount_approver_user_id == in_charge.id
    assert bill.discount_approved_at == NOW


def test_approved_discount_remains_valid_after_policy_change(stage5_session):
    owner, cashier, in_charge, product = _prepare(
        stage5_session,
        with_in_charge=True,
    )
    assert in_charge is not None
    bill = _create_bill(stage5_session, actor=cashier, product=product, quantity=2)
    approver_session = _auth_session(stage5_session, in_charge)
    auth_service.set_pin(stage5_session, approver_session, pin="123456", now=NOW)
    billing_service.set_discount(
        stage5_session,
        actor=cashier,
        bill_id=bill.id,
        expected_version=1,
        discount_type="fixed",
        discount_value=1200,
        reason="Six percent with In-charge approval",
        approver_session=approver_session,
        approver_pin="123456",
        now=NOW,
    )

    billing_service.set_role_discount_limit(
        stage5_session,
        actor=owner,
        role_name="Cashier",
        max_discount_basis_points=300,
        reason="New approval threshold",
        now=NOW,
    )

    assert bill.discount_approver_user_id == in_charge.id
    assert bill.discount_approved_at == NOW
    assert bill.discount_paise == 1200
    policy = stage5_session.scalar(
        select(models.DiscountPolicy).join(models.Role).where(models.Role.name == "Cashier")
    )
    assert policy is not None and policy.max_discount_basis_points == 300


def test_setting_changes_cannot_invalidate_active_bills(stage5_session):
    owner, cashier, _in_charge, product = _prepare(stage5_session)
    bill = _create_bill(stage5_session, actor=cashier, product=product, quantity=2)
    billing_service.set_discount(
        stage5_session,
        actor=cashier,
        bill_id=bill.id,
        expected_version=1,
        discount_type="percentage",
        discount_value=500,
        reason="Allowed at the current cashier limit",
        now=NOW,
    )
    with pytest.raises(DiscountValidationError):
        billing_service.set_role_discount_limit(
            stage5_session,
            actor=owner,
            role_name="Cashier",
            max_discount_basis_points=300,
            reason="Test stricter policy",
            now=NOW,
        )
    with pytest.raises(BillingValidationError):
        billing_service.set_max_quantity_per_line(
            stage5_session,
            actor=owner,
            maximum=1,
            now=NOW,
        )
    policy = stage5_session.scalar(
        select(models.DiscountPolicy).join(models.Role).where(models.Role.name == "Cashier")
    )
    settings = stage5_session.get(models.BillingSettings, 1)
    assert policy is not None and policy.max_discount_basis_points == 500
    assert settings is not None and settings.max_quantity_per_line == 99


def test_discount_policy_change_requires_reason_and_audits_atomically(
    stage5_session, monkeypatch
):
    owner, _cashier, _in_charge, _product = _prepare(stage5_session)
    policy = stage5_session.scalar(
        select(models.DiscountPolicy).join(models.Role).where(models.Role.name == "Cashier")
    )
    assert policy is not None

    with pytest.raises(BillingValidationError):
        billing_service.set_role_discount_limit(
            stage5_session,
            actor=owner,
            role_name="Cashier",
            max_discount_basis_points=450,
            reason="  ",
            now=NOW,
        )
    assert policy.max_discount_basis_points == 500

    original_log = billing_service.audit_service.log

    def fail_audit(*_args, **_kwargs):
        raise RuntimeError("simulated audit failure")

    monkeypatch.setattr(billing_service.audit_service, "log", fail_audit)
    with pytest.raises(RuntimeError, match="simulated audit failure"):
        billing_service.set_role_discount_limit(
            stage5_session,
            actor=owner,
            role_name="Cashier",
            max_discount_basis_points=450,
            reason="Approved weekday promotion",
            now=NOW,
        )
    stage5_session.refresh(policy)
    assert policy.max_discount_basis_points == 500
    monkeypatch.setattr(billing_service.audit_service, "log", original_log)

    billing_service.set_role_discount_limit(
        stage5_session,
        actor=owner,
        role_name="Cashier",
        max_discount_basis_points=450,
        reason="Approved weekday promotion",
        now=NOW,
    )
    audit = stage5_session.scalar(
        select(models.AuditLog).where(
            models.AuditLog.action == "discount_policy_changed"
        )
    )
    assert audit is not None
    assert audit.reason == "Approved weekday promotion"
    assert policy.max_discount_basis_points == 450
    assert audit_service.verify_chain(stage5_session) is None


@pytest.mark.parametrize("role_name", ["Cashier", "In-charge"])
def test_non_owner_cannot_change_discount_policy(stage5_session, role_name):
    _owner, cashier, in_charge, _product = _prepare(
        stage5_session,
        with_in_charge=role_name == "In-charge",
    )
    actor = cashier if role_name == "Cashier" else in_charge
    assert actor is not None

    with pytest.raises(AuthorizationError):
        billing_service.set_role_discount_limit(
            stage5_session,
            actor=actor,
            role_name="Cashier",
            max_discount_basis_points=400,
            reason="Attempted unauthorized change",
            now=NOW,
        )
    policy = stage5_session.scalar(
        select(models.DiscountPolicy).join(models.Role).where(models.Role.name == "Cashier")
    )
    assert policy is not None and policy.max_discount_basis_points == 500


def test_percentage_discount_is_rejected_when_subtotal_is_zero(stage5_session):
    _owner, cashier, _in_charge, _product = _prepare(stage5_session)
    bill_id = billing_service.create_bill(
        stage5_session,
        actor=cashier,
        client_request_uuid=uuid4(),
        bill_type="counter",
        initial_items=[],
        now=NOW,
    )

    with pytest.raises(DiscountValidationError, match="subtotal must be positive"):
        billing_service.set_discount(
            stage5_session,
            actor=cashier,
            bill_id=bill_id,
            expected_version=1,
            discount_type="percentage",
            discount_value=500,
            reason="No items are discountable",
            now=NOW,
        )
    bill = stage5_session.get(models.Bill, bill_id)
    assert bill is not None
    assert bill.discount_paise == 0
    assert bill.discount_input_type is None


def test_initial_item_event_failure_rolls_back_bill_creation(stage5_session, monkeypatch):
    _owner, cashier, _in_charge, product = _prepare(stage5_session)
    original_append_event = billing_service._append_event

    def fail_item_event(session, bill, **kwargs):
        if kwargs["event_type"] == "item_added":
            raise RuntimeError("simulated item event failure")
        return original_append_event(session, bill, **kwargs)

    monkeypatch.setattr(billing_service, "_append_event", fail_item_event)
    with pytest.raises(RuntimeError, match="simulated item event failure"):
        billing_service.create_bill(
            stage5_session,
            actor=cashier,
            client_request_uuid=uuid4(),
            bill_type="counter",
            initial_items=[{"product_id": product.id, "quantity": 1}],
            now=NOW,
        )
    assert stage5_session.scalar(select(models.Bill.id)) is None
    assert stage5_session.scalar(select(models.BillEvent.id)) is None
    assert stage5_session.scalar(select(models.BillItem.id)) is None


def test_owner_can_reprice_held_bill_with_append_only_history(stage5_session):
    owner, cashier, _in_charge, product = _prepare(stage5_session)
    bill = _create_bill(stage5_session, actor=cashier, product=product, quantity=2)
    billing_service.hold_bill(
        stage5_session,
        actor=cashier,
        bill_id=bill.id,
        expected_version=1,
        reason="Customer will return",
        now=NOW,
    )
    item = bill.items[0]
    history_count = len(stage5_session.scalars(select(models.ProductPriceHistory)).all())

    billing_service.reprice_held_bill_item(
        stage5_session,
        actor=owner,
        bill_id=bill.id,
        item_id=item.id,
        expected_version=2,
        new_unit_price_paise=12500,
        reason="Owner honored updated menu price",
        now=NOW,
    )

    stage5_session.refresh(bill)
    stage5_session.refresh(item)
    assert item.unit_price_paise == 12500
    assert item.line_total_paise == 25000
    assert bill.subtotal_paise == 25000
    assert bill.final_total_paise == 25000
    assert bill.version == 3
    assert product.current_price_paise == 10000
    assert len(stage5_session.scalars(select(models.ProductPriceHistory)).all()) == history_count
    event = stage5_session.scalar(
        select(models.BillEvent).where(models.BillEvent.event_type == "bill_item_repriced")
    )
    assert event is not None
    assert event.reason == "Owner honored updated menu price"
    assert json.loads(event.event_data)["old_unit_price_paise"] == 10000
    assert json.loads(event.event_data)["new_unit_price_paise"] == 12500
    audit = stage5_session.scalar(
        select(models.AuditLog).where(models.AuditLog.action == "bill_item_repriced")
    )
    assert audit is not None
    assert audit.reason == event.reason


def test_reprice_audit_failure_rolls_back_held_bill(stage5_session, monkeypatch):
    owner, cashier, _in_charge, product = _prepare(stage5_session)
    bill = _create_bill(stage5_session, actor=cashier, product=product)
    billing_service.hold_bill(
        stage5_session,
        actor=cashier,
        bill_id=bill.id,
        expected_version=1,
        reason="Awaiting customer",
        now=NOW,
    )
    item = bill.items[0]

    def fail_audit(*_args, **_kwargs):
        raise RuntimeError("simulated repricing audit failure")

    monkeypatch.setattr(billing_service.audit_service, "log", fail_audit)
    with pytest.raises(RuntimeError, match="simulated repricing audit failure"):
        billing_service.reprice_held_bill_item(
            stage5_session,
            actor=owner,
            bill_id=bill.id,
            item_id=item.id,
            expected_version=2,
            new_unit_price_paise=11000,
            reason="Menu was updated",
            now=NOW,
        )
    stage5_session.refresh(bill)
    stage5_session.refresh(item)
    assert item.unit_price_paise == 10000
    assert bill.subtotal_paise == 10000
    assert bill.version == 2
    assert stage5_session.scalar(
        select(models.BillEvent).where(models.BillEvent.event_type == "bill_item_repriced")
    ) is None


def test_non_owner_cannot_reprice_held_bill(stage5_session):
    _owner, cashier, _in_charge, product = _prepare(stage5_session)
    bill = _create_bill(stage5_session, actor=cashier, product=product)
    billing_service.hold_bill(
        stage5_session,
        actor=cashier,
        bill_id=bill.id,
        expected_version=1,
        reason="Waiting",
        now=NOW,
    )

    with pytest.raises(AuthorizationError):
        billing_service.reprice_held_bill_item(
            stage5_session,
            actor=cashier,
            bill_id=bill.id,
            item_id=bill.items[0].id,
            expected_version=2,
            new_unit_price_paise=11000,
            reason="Unauthorized",
            now=NOW,
        )


@pytest.mark.parametrize("status", ["draft", "held"])
def test_shift_close_is_blocked_by_any_active_bill(stage5_session, status):
    _owner, cashier, _in_charge, product = _prepare(stage5_session)
    bill = _create_bill(stage5_session, actor=cashier, product=product)
    if status == "held":
        billing_service.hold_bill(
            stage5_session,
            actor=cashier,
            bill_id=bill.id,
            expected_version=1,
            reason="Customer paused",
            now=NOW,
        )
    shift_id = stage5_session.scalar(
        select(models.Shift.id).where(models.Shift.user_id == cashier.id)
    )

    with pytest.raises(shift_service.OpenBillsPreventShiftCloseError):
        shift_service.close_shift(
            stage5_session,
            actor=cashier,
            shift_id=shift_id,
            counted_cash_paise=0,
            now=NOW,
        )
    shift = stage5_session.get(models.Shift, shift_id)
    assert shift is not None and shift.status == "open"


@pytest.mark.parametrize("status", ["draft", "held"])
def test_business_day_close_is_blocked_by_any_active_bill(
    stage5_session, status, monkeypatch
):
    owner, cashier, _in_charge, product = _prepare(stage5_session)
    bill = _create_bill(stage5_session, actor=cashier, product=product)
    if status == "held":
        billing_service.hold_bill(
            stage5_session,
            actor=cashier,
            bill_id=bill.id,
            expected_version=1,
            reason="Customer paused",
            now=NOW,
        )

    # Isolate the bill guard: normal operation must also close all shifts first.
    monkeypatch.setattr(
        business_day_service.shift_repository,
        "count_open_for_business_day",
        lambda *_args: 0,
    )
    with pytest.raises(business_day_service.ActiveBillsPreventBusinessDayCloseError):
        business_day_service.close_business_day(
            stage5_session,
            actor=owner,
            now=NOW,
        )
    day = stage5_session.scalar(
        select(models.BusinessDay).where(models.BusinessDay.status == "open")
    )
    assert day is not None


def test_held_bill_cross_cashier_access_is_reasoned_audited_and_logged(stage5_session):
    _owner, cashier, in_charge, product = _prepare(
        stage5_session,
        with_in_charge=True,
    )
    assert in_charge is not None
    other_cashier = _user(stage5_session, code="CASH002", role_name="Cashier")
    bill = _create_bill(stage5_session, actor=cashier, product=product)
    billing_service.hold_bill(
        stage5_session,
        actor=cashier,
        bill_id=bill.id,
        expected_version=1,
        reason="Waiting for customer",
        now=NOW,
    )

    with pytest.raises(AuthorizationError):
        billing_service.get_bill(stage5_session, actor=other_cashier, bill_id=bill.id)

    with pytest.raises(BillingValidationError):
        billing_service.list_other_held_bills(
            stage5_session,
            actor=in_charge,
            reason=" ",
            now=NOW,
        )
    listed = billing_service.list_other_held_bills(
        stage5_session,
        actor=in_charge,
        reason="Covering cashier break",
        now=NOW,
    )
    assert [item.id for item in listed] == [bill.id]
    assert billing_service.list_bills(stage5_session, actor=in_charge) == []

    billing_service.resume_bill(
        stage5_session,
        actor=in_charge,
        bill_id=bill.id,
        expected_version=2,
        reason="Resume for cashier break coverage",
        now=NOW,
    )
    assert bill.status == "draft"
    assert bill.current_operator_user_id == in_charge.id
    assert [event.event_type for event in bill.events][-1] == "bill_resumed"

    audit_actions = set(
        stage5_session.scalars(select(models.AuditLog.action)).all()
    )
    assert {"bill_held", "bill_resumed", "cross_cashier_bill_access"} <= audit_actions
    assert stage5_session.scalar(
        select(models.AuditLog).where(models.AuditLog.action == "bill_resumed")
    ).reason == "Resume for cashier break coverage"


def test_discard_is_audited_and_never_deletes_bill(stage5_session):
    _owner, cashier, _in_charge, product = _prepare(stage5_session)
    bill = _create_bill(stage5_session, actor=cashier, product=product)
    bill_id = bill.id
    billing_service.discard_bill(
        stage5_session,
        actor=cashier,
        bill_id=bill_id,
        expected_version=1,
        reason="Customer cancelled draft before finalization",
        now=NOW,
    )
    stage5_session.expire_all()
    persisted = stage5_session.get(models.Bill, bill_id)
    assert persisted is not None
    assert persisted.status == "discarded"
    assert persisted.discarded_at == NOW
    assert stage5_session.scalar(
        select(models.AuditLog).where(models.AuditLog.action == "bill_discarded")
    ) is not None
    assert stage5_session.scalar(
        select(models.BillEvent).where(models.BillEvent.event_type == "bill_discarded")
    ) is not None


def test_event_failure_rolls_back_item_and_totals(stage5_session, monkeypatch):
    _owner, cashier, _in_charge, product = _prepare(stage5_session)
    bill = billing_service.create_bill(
        stage5_session,
        actor=cashier,
        client_request_uuid=uuid4(),
        bill_type="takeaway",
        now=NOW,
    )

    append_event = billing_service._append_event

    def fail_item_event(session, bill, **kwargs):
        if kwargs["event_type"] == "item_added":
            raise RuntimeError("injected bill event failure")
        return append_event(session, bill, **kwargs)

    monkeypatch.setattr(billing_service, "_append_event", fail_item_event)
    with pytest.raises(RuntimeError, match="injected bill event failure"):
        billing_service.add_item(
            stage5_session,
            actor=cashier,
            bill_id=bill,
            expected_version=1,
            product_id=product.id,
            quantity=1,
            now=NOW,
        )
    stage5_session.expire_all()
    persisted = billing_service.get_bill(stage5_session, actor=cashier, bill_id=bill)
    assert persisted.items == []
    assert persisted.version == 1
    assert persisted.subtotal_paise == 0
    assert [event.event_type for event in persisted.events] == ["bill_created"]


def test_concurrent_item_edits_allow_one_version_and_reject_the_other(stage5_session):
    _owner, cashier, _in_charge, product = _prepare(stage5_session)
    bill = _create_bill(stage5_session, actor=cashier, product=product)
    engine = create_engine(
        stage5_session.get_bind().url,
        connect_args={"check_same_thread": False, "timeout": 30},
        poolclass=NullPool,
    )
    configure_sqlite_engine(engine)
    connections = [engine.connect(), engine.connect()]
    worker_sessions = [Session(bind=connection) for connection in connections]
    barrier = Barrier(2)
    cashier_id = cashier.id
    bill_id = bill.id
    product_id = product.id

    def edit_once(worker_session):
        worker_actor = worker_session.get(models.User, cashier_id)
        assert worker_actor is not None
        barrier.wait(timeout=5)
        try:
            billing_service.add_item(
                worker_session,
                actor=worker_actor,
                bill_id=bill_id,
                expected_version=1,
                product_id=product_id,
                quantity=1,
                now=NOW,
            )
            return "updated"
        except StaleBillVersionError:
            return "stale"

    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(edit_once, worker_sessions))
    finally:
        for worker_session in worker_sessions:
            worker_session.close()
        for connection in connections:
            connection.close()
        engine.dispose()
    assert sorted(outcomes) == ["stale", "updated"]
    stage5_session.expire_all()
    refreshed = billing_service.get_bill(stage5_session, actor=cashier, bill_id=bill.id)
    assert refreshed.version == 2
    assert len(refreshed.items) == 2


def test_held_bills_block_business_day_close_with_a_service_error(
    stage5_session, monkeypatch
):
    owner, cashier, _in_charge, product = _prepare(stage5_session)
    bill = _create_bill(stage5_session, actor=cashier, product=product)
    billing_service.hold_bill(
        stage5_session,
        actor=cashier,
        bill_id=bill.id,
        expected_version=1,
        reason="Park for later",
        now=NOW,
    )
    monkeypatch.setattr(
        business_day_service.shift_repository,
        "count_open_for_business_day",
        lambda *_args: 0,
    )
    with pytest.raises(business_day_service.HeldBillsPreventBusinessDayCloseError):
        business_day_service.close_business_day(
            stage5_session,
            actor=owner,
            now=NOW,
        )


def test_canonical_hash_has_fixed_vector_and_rejects_floats():
    payload = {"z": "é", "a": 1}
    assert canonical_json(payload) == '{"a":1,"z":"é"}'
    assert canonical_hash(payload) == "caf29a7678818fe9c4c02ca773415680d64ee847dc98583e6b55be8d3e43f9ad"
    with pytest.raises(TypeError, match="unsupported canonical JSON type: float"):
        canonical_json({"amount": 1.25})
