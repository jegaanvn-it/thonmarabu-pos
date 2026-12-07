from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta, timezone

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from app import models
from app.services import audit_service, business_day_service, credential_security, shift_service
from app.services.permissions import AuthorizationError

IST = timezone(timedelta(hours=5, minutes=30), name="Asia/Kolkata")


def _create_user(session, *, user_code: str, role_name: str) -> models.User:
    role = session.scalar(select(models.Role).where(models.Role.name == role_name))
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
    session.add(user)
    session.commit()
    return user


def _at_ist_noon(day: date) -> datetime:
    return datetime.combine(day, time(12), tzinfo=IST).astimezone(UTC)


def test_business_day_rejects_proposed_past_and_future_dates(stage5_session):
    owner = _create_user(stage5_session, user_code="OWNER001", role_name="Owner")
    today = date(2026, 12, 1)
    now = _at_ist_noon(today)

    for proposed in (today - timedelta(days=1), today + timedelta(days=1)):
        with pytest.raises(business_day_service.BusinessDayValidationError):
            business_day_service.open_business_day(
                stage5_session,
                actor=owner,
                business_date=proposed,
                now=now,
            )

    assert stage5_session.scalar(select(models.BusinessDay.id)) is None


def test_closed_business_date_cannot_be_opened_again(stage5_session):
    owner = _create_user(stage5_session, user_code="OWNER001", role_name="Owner")
    today = date(2026, 12, 1)
    opened_at = _at_ist_noon(today)
    business_day_service.open_business_day(
        stage5_session,
        actor=owner,
        business_date=today,
        now=opened_at,
    )
    business_day_service.close_business_day(
        stage5_session,
        actor=owner,
        now=opened_at + timedelta(hours=1),
    )

    with pytest.raises(business_day_service.BusinessDayValidationError):
        business_day_service.open_business_day(
            stage5_session,
            actor=owner,
            business_date=today,
            now=opened_at + timedelta(hours=2),
        )

    assert stage5_session.scalar(
        select(models.BusinessDay).where(models.BusinessDay.business_date == today)
    ).status == "closed"


def test_business_date_unique_index_rejects_duplicate_rows(stage5_session):
    owner = _create_user(stage5_session, user_code="OWNER001", role_name="Owner")
    now = _at_ist_noon(date(2026, 12, 1))
    business_day_service.open_business_day(
        stage5_session,
        actor=owner,
        business_date=date(2026, 12, 1),
        now=now,
    )

    with pytest.raises(IntegrityError):
        stage5_session.execute(
            text(
                "INSERT INTO business_days "
                "(business_date, status, opened_by_user_id, opened_at) "
                "VALUES ('2026-12-01', 'open', :owner_id, :opened_at)"
            ),
            {"owner_id": owner.id, "opened_at": now.isoformat()},
        )
        stage5_session.commit()
    stage5_session.rollback()


def test_ist_business_date_changes_at_india_midnight(stage5_session):
    owner = _create_user(stage5_session, user_code="OWNER001", role_name="Owner")
    before_midnight_utc = datetime(2026, 11, 30, 18, 29, 59, tzinfo=UTC)
    first_day = business_day_service.open_business_day(
        stage5_session,
        actor=owner,
        business_date=date(2026, 11, 30),
        now=before_midnight_utc,
    )
    business_day_service.close_business_day(
        stage5_session,
        actor=owner,
        now=before_midnight_utc + timedelta(seconds=1),
    )

    next_day_utc = datetime(2026, 11, 30, 18, 30, tzinfo=UTC)
    second_day = business_day_service.open_business_day(
        stage5_session,
        actor=owner,
        business_date=date(2026, 12, 1),
        now=next_day_utc,
    )

    assert stage5_session.get(models.BusinessDay, first_day).business_date == date(
        2026, 11, 30
    )
    assert stage5_session.get(models.BusinessDay, second_day).business_date == date(
        2026, 12, 1
    )


def test_shift_open_and_close_require_explicit_integer_cash(stage5_session):
    owner = _create_user(stage5_session, user_code="OWNER001", role_name="Owner")
    cashier = _create_user(stage5_session, user_code="CASH001", role_name="Cashier")
    now = _at_ist_noon(date(2026, 12, 1))
    business_day_service.open_business_day(
        stage5_session,
        actor=owner,
        business_date=date(2026, 12, 1),
        now=now,
    )

    for invalid_cash in (-1, 1.5, True):
        with pytest.raises(shift_service.ShiftValidationError):
            shift_service.open_shift(
                stage5_session,
                actor=cashier,
                opening_cash_paise=invalid_cash,
                now=now,
            )

    with pytest.raises(shift_service.ShiftValidationError):
        shift_service.open_shift(stage5_session, actor=cashier, now=now)

    shift_id = shift_service.open_shift(
        stage5_session,
        actor=cashier,
        opening_cash_paise=0,
        now=now,
    )
    shift = stage5_session.get(models.Shift, shift_id)
    assert shift.opening_cash_paise == 0
    assert shift.counted_cash_paise is None
    assert not shift.forced

    with pytest.raises(shift_service.ShiftValidationError):
        shift_service.close_shift(
            stage5_session,
            actor=cashier,
            shift_id=shift_id,
            now=now + timedelta(hours=1),
        )
    with pytest.raises(shift_service.ShiftValidationError):
        shift_service.close_shift(
            stage5_session,
            actor=cashier,
            shift_id=shift_id,
            counted_cash_paise=-1,
            now=now + timedelta(hours=1),
        )

    shift_service.close_shift(
        stage5_session,
        actor=cashier,
        shift_id=shift_id,
        counted_cash_paise=12500,
        cash_difference_reason="Test cash discrepancy",
        now=now + timedelta(hours=1),
    )
    stage5_session.refresh(shift)
    assert shift.counted_cash_paise == 12500
    assert not shift.forced


def test_cross_user_shift_close_records_forced_cash_reason_and_audit(stage5_session):
    owner = _create_user(stage5_session, user_code="OWNER001", role_name="Owner")
    cashier = _create_user(stage5_session, user_code="CASH001", role_name="Cashier")
    manager = _create_user(stage5_session, user_code="INCH001", role_name="In-charge")
    now = _at_ist_noon(date(2026, 12, 1))
    business_day_service.open_business_day(
        stage5_session,
        actor=owner,
        business_date=date(2026, 12, 1),
        now=now,
    )
    shift_id = shift_service.open_shift(
        stage5_session,
        actor=cashier,
        opening_cash_paise=8000,
        now=now,
    )

    shift_service.close_shift(
        stage5_session,
        actor=manager,
        shift_id=shift_id,
        counted_cash_paise=7000,
        reason="Cashier left before handover",
        now=now + timedelta(hours=1),
    )

    shift = stage5_session.get(models.Shift, shift_id)
    audit = stage5_session.scalar(
        select(models.AuditLog).where(
            models.AuditLog.entity == "shifts",
            models.AuditLog.entity_id == shift_id,
            models.AuditLog.action == "shift_closed_by_manager",
        )
    )
    assert shift.status == "closed"
    assert shift.closed_by_user_id == manager.id
    assert shift.counted_cash_paise == 7000
    assert shift.close_reason == "Cashier left before handover"
    assert shift.forced is True
    assert audit is not None and audit.action == "shift_closed_by_manager"


@pytest.mark.parametrize("manager_role", ["Owner", "In-charge"])
def test_owner_and_incharge_can_close_day_but_cashier_cannot(
    stage5_session, manager_role
):
    opener = _create_user(stage5_session, user_code="OWNER001", role_name="Owner")
    manager = _create_user(stage5_session, user_code="MANAGER1", role_name=manager_role)
    now = _at_ist_noon(date(2026, 12, 1))
    day_id = business_day_service.open_business_day(
        stage5_session,
        actor=opener,
        business_date=date(2026, 12, 1),
        now=now,
    )

    business_day_service.close_business_day(
        stage5_session,
        actor=manager,
        now=now + timedelta(hours=1),
    )
    day = stage5_session.get(models.BusinessDay, day_id)
    assert day.status == "closed" and day.closed_by_user_id == manager.id
    assert stage5_session.scalar(
        select(models.AuditLog).where(
            models.AuditLog.action == "business_day_closed",
            models.AuditLog.entity_id == day_id,
        )
    ) is not None


def test_business_day_close_rejects_cashier(stage5_session):
    owner = _create_user(stage5_session, user_code="OWNER001", role_name="Owner")
    cashier = _create_user(stage5_session, user_code="CASH001", role_name="Cashier")
    now = _at_ist_noon(date(2026, 12, 1))
    business_day_service.open_business_day(
        stage5_session,
        actor=owner,
        business_date=date(2026, 12, 1),
        now=now,
    )

    with pytest.raises(AuthorizationError):
        business_day_service.close_business_day(
            stage5_session,
            actor=cashier,
            now=now + timedelta(hours=1),
        )


def test_shift_close_and_audit_rollback_together(stage5_session, monkeypatch):
    owner = _create_user(stage5_session, user_code="OWNER001", role_name="Owner")
    cashier = _create_user(stage5_session, user_code="CASH001", role_name="Cashier")
    now = _at_ist_noon(date(2026, 12, 1))
    business_day_service.open_business_day(
        stage5_session,
        actor=owner,
        business_date=date(2026, 12, 1),
        now=now,
    )
    shift_id = shift_service.open_shift(
        stage5_session,
        actor=cashier,
        opening_cash_paise=0,
        now=now,
    )

    def fail_audit(*args, **kwargs):
        raise RuntimeError("audit insert failed")

    monkeypatch.setattr(audit_service, "log", fail_audit)
    with pytest.raises(RuntimeError, match="audit insert failed"):
        shift_service.close_shift(
            stage5_session,
            actor=cashier,
            shift_id=shift_id,
            counted_cash_paise=0,
            now=now + timedelta(hours=1),
        )

    stage5_session.expire_all()
    assert stage5_session.get(models.Shift, shift_id).status == "open"


def test_business_day_close_and_audit_rollback_together(stage5_session, monkeypatch):
    owner = _create_user(stage5_session, user_code="OWNER001", role_name="Owner")
    now = _at_ist_noon(date(2026, 12, 1))
    day_id = business_day_service.open_business_day(
        stage5_session,
        actor=owner,
        business_date=date(2026, 12, 1),
        now=now,
    )

    def fail_audit(*args, **kwargs):
        raise RuntimeError("audit insert failed")

    monkeypatch.setattr(audit_service, "log", fail_audit)
    with pytest.raises(RuntimeError, match="audit insert failed"):
        business_day_service.close_business_day(
            stage5_session,
            actor=owner,
            now=now + timedelta(hours=1),
        )

    stage5_session.expire_all()
    assert stage5_session.get(models.BusinessDay, day_id).status == "open"
