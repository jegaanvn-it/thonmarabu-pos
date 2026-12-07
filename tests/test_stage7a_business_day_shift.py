from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime
from threading import Barrier

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from app import models
from app.services import audit_service, business_day_service, credential_security, shift_service
from app.services.permissions import AuthorizationError


def _create_user(stage5_session, *, user_code: str, role_name: str) -> models.User:
    role = stage5_session.scalar(select(models.Role).where(models.Role.name == role_name))
    assert role is not None
    user = models.User(
        user_code=user_code,
        name=f"{role_name} {user_code}",
        password_hash=credential_security.hash_password("Test password 123!"),
        role=role,
        joining_date=date(2026, 11, 30),
        is_active=True,
        must_change_password=False,
    )
    stage5_session.add(user)
    stage5_session.commit()
    stage5_session.refresh(user)
    return user


def _get_business_day(session: Session, day_id: int) -> models.BusinessDay:
    day = session.get(models.BusinessDay, day_id)
    assert day is not None
    return day


def _get_shift(session: Session, shift_id: int) -> models.Shift:
    shift = session.get(models.Shift, shift_id)
    assert shift is not None
    return shift


def test_owner_opens_business_day_using_ist_date_and_history_is_persisted(stage5_session):
    owner = _create_user(stage5_session, user_code="OWNER001", role_name="Owner")
    opened_at = datetime(2026, 11, 30, 18, 45, tzinfo=UTC)  # 00:15 on Dec 1 in India.

    day_id = business_day_service.open_business_day(
        stage5_session,
        actor=owner,
        now=opened_at,
    )

    day = _get_business_day(stage5_session, day_id)
    assert day.business_date == date(2026, 12, 1)
    assert day.status == "open"
    assert day.opened_by_user_id == owner.id
    assert day.opened_at == opened_at
    assert stage5_session.scalar(select(models.BusinessDay).where(
        models.BusinessDay.status == "open"
    )).id == day_id


@pytest.mark.parametrize("role_name", ["In-charge", "Cashier"])
def test_only_owner_can_open_business_day(stage5_session, role_name):
    actor = _create_user(stage5_session, user_code="USER001", role_name=role_name)

    with pytest.raises(AuthorizationError):
        business_day_service.open_business_day(
            stage5_session,
            actor=actor,
            now=datetime(2026, 11, 30, tzinfo=UTC),
        )

    assert stage5_session.scalar(select(models.BusinessDay.id)) is None


def test_only_one_business_day_can_be_open_at_a_time(stage5_session):
    owner = _create_user(stage5_session, user_code="OWNER001", role_name="Owner")
    business_day_service.open_business_day(
        stage5_session,
        actor=owner,
        now=datetime(2026, 11, 30, tzinfo=UTC),
    )

    with pytest.raises(business_day_service.BusinessDayAlreadyOpenError):
        business_day_service.open_business_day(
            stage5_session,
            actor=owner,
            now=datetime(2026, 12, 1, tzinfo=UTC),
        )

    assert stage5_session.scalar(
        select(models.BusinessDay.id).where(models.BusinessDay.status == "open")
    ) is not None


def test_active_business_day_does_not_roll_over_at_midnight(stage5_session):
    owner = _create_user(stage5_session, user_code="OWNER001", role_name="Owner")
    cashier = _create_user(stage5_session, user_code="CASH001", role_name="Cashier")
    day_id = business_day_service.open_business_day(
        stage5_session,
        actor=owner,
        now=datetime(2026, 11, 30, 18, 45, tzinfo=UTC),
    )

    shift_id = shift_service.open_shift(
        stage5_session,
        actor=cashier,
        opening_cash_paise=0,
        now=datetime(2026, 12, 1, 20, tzinfo=UTC),
    )

    assert _get_business_day(stage5_session, day_id).business_date == date(2026, 12, 1)
    assert _get_shift(stage5_session, shift_id).business_day_id == day_id


def test_closed_business_day_history_is_preserved_when_next_day_opens(stage5_session):
    owner = _create_user(stage5_session, user_code="OWNER001", role_name="Owner")
    opened_at = datetime(2026, 11, 30, 10, tzinfo=UTC)
    day_id = business_day_service.open_business_day(
        stage5_session,
        actor=owner,
        now=opened_at,
    )
    business_day_service.close_business_day(
        stage5_session,
        actor=owner,
        now=datetime(2026, 11, 30, 11, tzinfo=UTC),
    )

    next_day_id = business_day_service.open_business_day(
        stage5_session,
        actor=owner,
        now=datetime(2026, 12, 1, 12, tzinfo=UTC),
    )
    assert _get_business_day(stage5_session, day_id).status == "closed"
    assert _get_business_day(stage5_session, next_day_id).business_date == date(2026, 12, 1)


def test_shift_cannot_open_without_an_active_business_day(stage5_session):
    cashier = _create_user(stage5_session, user_code="CASH001", role_name="Cashier")

    with pytest.raises(shift_service.NoOpenBusinessDayError):
        shift_service.open_shift(
            stage5_session,
            actor=cashier,
            opening_cash_paise=0,
            now=datetime(2026, 11, 30, tzinfo=UTC),
        )


def test_cashier_can_open_and_close_own_shift_with_audit(stage5_session):
    owner = _create_user(stage5_session, user_code="OWNER001", role_name="Owner")
    cashier = _create_user(stage5_session, user_code="CASH001", role_name="Cashier")
    opened_at = datetime(2026, 11, 30, 5, tzinfo=UTC)
    closed_at = datetime(2026, 11, 30, 13, tzinfo=UTC)
    day_id = business_day_service.open_business_day(
        stage5_session,
        actor=owner,
        now=opened_at,
    )

    shift_id = shift_service.open_shift(
        stage5_session, actor=cashier, opening_cash_paise=0, now=opened_at
    )
    shift_service.close_shift(
        stage5_session,
        actor=cashier,
        shift_id=shift_id,
        counted_cash_paise=0,
        now=closed_at,
    )

    shift = _get_shift(stage5_session, shift_id)
    assert shift.business_day_id == day_id
    assert shift.user_id == cashier.id
    assert shift.status == "closed"
    assert shift.opened_at == opened_at
    assert shift.closed_at == closed_at
    assert shift.closed_by_user_id == cashier.id
    assert shift.close_reason is None
    audit_actions = set(
        stage5_session.scalars(select(models.AuditLog.action)).all()
    )
    assert {"business_day_opened", "shift_opened", "shift_closed"} <= audit_actions
    assert audit_service.verify_chain(stage5_session) is None


def test_user_cannot_open_a_second_shift(stage5_session):
    owner = _create_user(stage5_session, user_code="OWNER001", role_name="Owner")
    cashier = _create_user(stage5_session, user_code="CASH001", role_name="Cashier")
    opened_at = datetime(2026, 11, 30, tzinfo=UTC)
    business_day_service.open_business_day(stage5_session, actor=owner, now=opened_at)
    first_shift_id = shift_service.open_shift(
        stage5_session,
        actor=cashier,
        opening_cash_paise=0,
        now=opened_at,
    )

    with pytest.raises(shift_service.UserAlreadyHasOpenShiftError):
        shift_service.open_shift(
            stage5_session,
            actor=cashier,
            opening_cash_paise=0,
            now=datetime(2026, 11, 30, 1, tzinfo=UTC),
        )

    assert _get_shift(stage5_session, first_shift_id).status == "open"


@pytest.mark.parametrize(
    ("manager_code", "manager_role"),
    [("INCH001", "In-charge"), ("OWNER002", "Owner")],
)
def test_owner_or_incharge_can_close_another_users_shift_only_with_reason(
    stage5_session,
    manager_code,
    manager_role,
):
    owner = _create_user(stage5_session, user_code="OWNER001", role_name="Owner")
    cashier = _create_user(stage5_session, user_code="CASH001", role_name="Cashier")
    manager = _create_user(
        stage5_session,
        user_code=manager_code,
        role_name=manager_role,
    )
    opened_at = datetime(2026, 11, 30, tzinfo=UTC)
    business_day_service.open_business_day(stage5_session, actor=owner, now=opened_at)
    shift_id = shift_service.open_shift(
        stage5_session, actor=cashier, opening_cash_paise=0, now=opened_at
    )

    with pytest.raises(shift_service.ShiftValidationError):
        shift_service.close_shift(
            stage5_session,
            actor=manager,
            shift_id=shift_id,
            counted_cash_paise=0,
            now=datetime(2026, 11, 30, 1, tzinfo=UTC),
        )

    shift_service.close_shift(
        stage5_session,
        actor=manager,
        shift_id=shift_id,
        counted_cash_paise=0,
        reason="Cashier left before closing the shift",
        now=datetime(2026, 11, 30, 2, tzinfo=UTC),
    )

    shift = _get_shift(stage5_session, shift_id)
    assert shift.status == "closed"
    assert shift.closed_by_user_id == manager.id
    assert shift.close_reason == "Cashier left before closing the shift"
    row = stage5_session.scalar(
        select(models.AuditLog).where(models.AuditLog.action == "shift_closed_by_manager")
    )
    assert row is not None
    assert row.user_id == manager.id
    assert row.reason == shift.close_reason


def test_cashier_cannot_close_another_users_shift(stage5_session):
    owner = _create_user(stage5_session, user_code="OWNER001", role_name="Owner")
    cashier = _create_user(stage5_session, user_code="CASH001", role_name="Cashier")
    other_cashier = _create_user(
        stage5_session,
        user_code="CASH002",
        role_name="Cashier",
    )
    opened_at = datetime(2026, 11, 30, tzinfo=UTC)
    business_day_service.open_business_day(stage5_session, actor=owner, now=opened_at)
    shift_id = shift_service.open_shift(
        stage5_session, actor=other_cashier, opening_cash_paise=0, now=opened_at
    )

    with pytest.raises(AuthorizationError):
        shift_service.close_shift(
            stage5_session,
            actor=cashier,
            shift_id=shift_id,
            counted_cash_paise=0,
            reason="Not my shift",
            now=datetime(2026, 11, 30, 1, tzinfo=UTC),
        )

    assert _get_shift(stage5_session, shift_id).status == "open"


def test_business_day_close_is_blocked_by_open_shift_in_service_and_database(
    stage5_session,
):
    owner = _create_user(stage5_session, user_code="OWNER001", role_name="Owner")
    cashier = _create_user(stage5_session, user_code="CASH001", role_name="Cashier")
    opened_at = datetime(2026, 11, 30, tzinfo=UTC)
    day_id = business_day_service.open_business_day(
        stage5_session,
        actor=owner,
        now=opened_at,
    )
    shift_service.open_shift(
        stage5_session, actor=cashier, opening_cash_paise=0, now=opened_at
    )

    with pytest.raises(business_day_service.OpenShiftsPreventBusinessDayCloseError):
        business_day_service.close_business_day(
            stage5_session,
            actor=owner,
            now=datetime(2026, 11, 30, 1, tzinfo=UTC),
        )

    stage5_session.rollback()
    with pytest.raises(IntegrityError):
        stage5_session.execute(
            text(
                "UPDATE business_days SET status='closed', closed_at='2026-11-30 "
                "01:00:00', closed_by_user_id=:owner_id WHERE id=:day_id"
            ),
            {"owner_id": owner.id, "day_id": day_id},
        )
    stage5_session.rollback()
    assert _get_business_day(stage5_session, day_id).status == "open"


def test_closed_day_and_shift_records_cannot_be_deleted_or_rewritten(stage5_session):
    owner = _create_user(stage5_session, user_code="OWNER001", role_name="Owner")
    cashier = _create_user(stage5_session, user_code="CASH001", role_name="Cashier")
    opened_at = datetime(2026, 11, 30, tzinfo=UTC)
    day_id = business_day_service.open_business_day(
        stage5_session,
        actor=owner,
        now=opened_at,
    )
    shift_id = shift_service.open_shift(
        stage5_session, actor=cashier, opening_cash_paise=0, now=opened_at
    )
    shift_service.close_shift(
        stage5_session,
        actor=cashier,
        shift_id=shift_id,
        counted_cash_paise=0,
        now=datetime(2026, 11, 30, 1, tzinfo=UTC),
    )
    business_day_service.close_business_day(
        stage5_session,
        actor=owner,
        now=datetime(2026, 11, 30, 2, tzinfo=UTC),
    )
    stage5_session.rollback()

    for statement, params in (
        ("DELETE FROM shifts WHERE id=:id", {"id": shift_id}),
        ("DELETE FROM business_days WHERE id=:id", {"id": day_id}),
        (
            "UPDATE shifts SET closed_at='2026-11-30 03:00:00' WHERE id=:id",
            {"id": shift_id},
        ),
        (
            (
                "UPDATE business_days SET status='open', closed_at=NULL, "
                "closed_by_user_id=NULL WHERE id=:id"
            ),
            {"id": day_id},
        ),
    ):
        with pytest.raises(IntegrityError):
            stage5_session.execute(text(statement), params)
        stage5_session.rollback()


def test_day_and_shift_cannot_close_before_open_time(stage5_session):
    owner = _create_user(stage5_session, user_code="OWNER001", role_name="Owner")
    cashier = _create_user(stage5_session, user_code="CASH001", role_name="Cashier")
    opened_at = datetime(2026, 11, 30, 10, tzinfo=UTC)
    day_id = business_day_service.open_business_day(
        stage5_session,
        actor=owner,
        now=opened_at,
    )
    shift_id = shift_service.open_shift(
        stage5_session, actor=cashier, opening_cash_paise=0, now=opened_at
    )

    with pytest.raises(shift_service.ShiftValidationError):
        shift_service.close_shift(
            stage5_session,
            actor=cashier,
            shift_id=shift_id,
            counted_cash_paise=0,
            now=datetime(2026, 11, 30, 9, tzinfo=UTC),
        )
    with pytest.raises(business_day_service.BusinessDayValidationError):
        business_day_service.close_business_day(
            stage5_session,
            actor=owner,
            now=datetime(2026, 11, 30, 9, tzinfo=UTC),
        )

    assert _get_business_day(stage5_session, day_id).status == "open"
    assert _get_shift(stage5_session, shift_id).status == "open"


def test_audit_failure_rolls_back_business_day_open(stage5_session, monkeypatch):
    owner = _create_user(stage5_session, user_code="OWNER001", role_name="Owner")

    def fail_audit(*args, **kwargs):
        raise RuntimeError("simulated audit storage failure")

    monkeypatch.setattr(business_day_service.audit_service, "log", fail_audit)
    with pytest.raises(RuntimeError, match="simulated audit storage failure"):
        business_day_service.open_business_day(
            stage5_session,
            actor=owner,
            now=datetime(2026, 11, 30, tzinfo=UTC),
        )

    assert stage5_session.scalar(select(models.BusinessDay.id)) is None


def test_audit_failure_rolls_back_shift_close(stage5_session, monkeypatch):
    owner = _create_user(stage5_session, user_code="OWNER001", role_name="Owner")
    cashier = _create_user(stage5_session, user_code="CASH001", role_name="Cashier")
    opened_at = datetime(2026, 11, 30, tzinfo=UTC)
    business_day_service.open_business_day(stage5_session, actor=owner, now=opened_at)
    shift_id = shift_service.open_shift(
        stage5_session, actor=cashier, opening_cash_paise=0, now=opened_at
    )

    def fail_audit(*args, **kwargs):
        raise RuntimeError("simulated audit storage failure")

    monkeypatch.setattr(shift_service.audit_service, "log", fail_audit)
    with pytest.raises(RuntimeError, match="simulated audit storage failure"):
        shift_service.close_shift(
            stage5_session,
            actor=cashier,
            shift_id=shift_id,
            counted_cash_paise=0,
            now=datetime(2026, 11, 30, 1, tzinfo=UTC),
        )

    assert _get_shift(stage5_session, shift_id).status == "open"


def test_concurrent_day_open_attempts_allow_exactly_one(stage5_session):
    owner_ids = [
        _create_user(
            stage5_session,
            user_code=f"OWNER00{index}",
            role_name="Owner",
        ).id
        for index in (1, 2)
    ]
    barrier = Barrier(2)
    engine = stage5_session.get_bind()

    def open_day(user_id: int) -> str:
        with Session(engine) as session:
            actor = session.scalar(
                select(models.User)
                .options(joinedload(models.User.role).joinedload(models.Role.permissions))
                .where(models.User.id == user_id)
            )
            assert actor is not None
            barrier.wait(timeout=10)
            try:
                business_day_service.open_business_day(
                    session,
                    actor=actor,
                    now=datetime(2026, 11, 30, tzinfo=UTC),
                )
            except business_day_service.BusinessDayAlreadyOpenError:
                return "already_open"
            return "opened"

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(open_day, owner_ids))

    assert sorted(results) == ["already_open", "opened"]
    assert stage5_session.scalar(
        select(models.BusinessDay.id).where(models.BusinessDay.status == "open")
    ) is not None
