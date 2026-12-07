from datetime import UTC, date, datetime

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app import models
from app.services import auth_service, user_service
from app.services.auth_service import LastActiveOwnerError

PASSWORD = "Correct Horse Battery 42!"
NEW_PASSWORD = "A Different Long Phrase 93!"
def _owner_session(session):
    now = datetime.now(UTC)
    setup = auth_service.bootstrap_first_owner(
        session,
        user_code="OWNER001",
        name="Shop Owner",
        password=PASSWORD,
        joining_date=date(2026, 11, 29),
        now=now,
    )
    auth_service.confirm_recovery_key(session, setup.recovery_key, now=now)
    token = auth_service.login(
        session,
        user_code="OWNER001",
        password=PASSWORD,
        now=now,
    )
    auth_service.change_password(
        session,
        token,
        current_password=PASSWORD,
        new_password=NEW_PASSWORD,
        now=now,
    )
    return token


def test_owner_can_create_edit_and_change_user_role_with_audit(stage5_session):
    actor = _owner_session(stage5_session)
    user_id = user_service.create_user(
        stage5_session,
        actor=actor,
        user_code="CASH001",
        name="Counter Cashier",
        role_name="Cashier",
        password=NEW_PASSWORD,
        joining_date=date(2026, 11, 29),
    )
    created = stage5_session.get(models.User, user_id)
    assert created is not None
    assert created.password_hash != NEW_PASSWORD
    assert created.must_change_password is True

    user_service.edit_user(
        stage5_session,
        actor=actor,
        user_id=user_id,
        name="Updated Cashier",
    )
    user_service.change_user_role(
        stage5_session,
        actor=actor,
        user_id=user_id,
        role_name="In-charge",
    )
    stage5_session.refresh(created)
    assert created.name == "Updated Cashier"
    assert created.role.name == "In-charge"

    changes = stage5_session.scalars(
        select(models.AuditLog).where(models.AuditLog.entity == "users")
    ).all()
    assert {row.action for row in changes} >= {
        "user_created",
        "user_updated",
        "user_role_changed",
    }
    assert all(NEW_PASSWORD not in (row.old_value or "") for row in changes)
    assert all(NEW_PASSWORD not in (row.new_value or "") for row in changes)


def test_only_owner_can_manage_users(stage5_session):
    owner_session = _owner_session(stage5_session)
    incharge_id = user_service.create_user(
        stage5_session,
        actor=owner_session,
        user_code="INCH001",
        name="Shift In-charge",
        role_name="In-charge",
        password=NEW_PASSWORD,
        joining_date=date(2026, 11, 29),
    )
    incharge = stage5_session.get(models.User, incharge_id)
    assert incharge is not None
    now = datetime.now(UTC)
    incharge_session = auth_service.login(
        stage5_session,
        user_code="INCH001",
        password=NEW_PASSWORD,
        now=now,
    )
    auth_service.change_password(
        stage5_session,
        incharge_session,
        current_password=NEW_PASSWORD,
        new_password=NEW_PASSWORD,
        now=now,
    )

    with pytest.raises(user_service.AuthorizationError):
        user_service.create_user(
            stage5_session,
            actor=incharge_session,
            user_code="CASH001",
            name="Cashier",
            role_name="Cashier",
            password=NEW_PASSWORD,
            joining_date=date(2026, 11, 29),
        )


def test_last_active_owner_is_blocked_by_service_and_database_trigger(stage5_session):
    actor = _owner_session(stage5_session)
    owner = stage5_session.get(models.User, actor.user_id)
    assert owner is not None

    with pytest.raises(LastActiveOwnerError):
        user_service.set_user_active(
            stage5_session,
            actor=actor,
            user_id=owner.id,
            is_active=False,
        )
    actor.validate()
    stage5_session.refresh(owner)
    assert owner.is_active is True

    with pytest.raises(IntegrityError):
        stage5_session.execute(
            models.User.__table__.update()
            .where(models.User.id == owner.id)
            .values(is_active=False)
        )
        stage5_session.commit()
    stage5_session.rollback()


def test_user_service_has_no_hard_delete_operation():
    assert not hasattr(user_service, "delete_user")
