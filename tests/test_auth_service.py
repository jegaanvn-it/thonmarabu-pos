from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError

from app import models
from app.services import auth_service
from app.services.auth_service import (
    AccountLockedError,
    DuplicateBootstrapError,
    InvalidCredentialsError,
    RecoveryKeyError,
    RecoveryKeyNotConfirmedError,
)
from app.services.credential_security import PasswordPolicyError, validate_pin
from app.services.permissions import has_permission

STRONG_PASSWORD = "4829"
NEW_PASSWORD = "202699"
TEST_NOW = datetime.now(UTC)


def _bootstrap(session):
    result = auth_service.bootstrap_first_owner(
        session,
        user_code="OWNER001",
        name="Shop Owner",
        password=STRONG_PASSWORD,
        joining_date=date(2026, 11, 29),
        now=TEST_NOW,
    )
    return result


def _confirm_and_login(session, recovery_key, password=STRONG_PASSWORD):
    auth_service.confirm_recovery_key(session, recovery_key, now=TEST_NOW)
    return auth_service.login(
        session,
        user_code="OWNER001",
        password=password,
        now=TEST_NOW,
    )


def test_bootstrap_creates_first_owner_and_returns_recovery_key_once(stage5_session):
    result = _bootstrap(stage5_session)
    owner = stage5_session.get(models.User, result.user_id)
    key_row = stage5_session.scalar(select(models.RecoveryKey))

    assert owner is not None
    assert owner.user_code == "OWNER001"
    assert owner.role.name == "Owner"
    assert owner.must_change_password is True
    assert owner.password_hash != STRONG_PASSWORD
    assert key_row is not None
    assert key_row.key_hash != result.recovery_key
    assert result.recovery_key not in str(
        stage5_session.scalars(select(models.AuditLog.new_value)).all()
    )
    assert key_row.confirmed_at is None


def test_bootstrap_can_only_be_completed_once(stage5_session):
    _bootstrap(stage5_session)

    with pytest.raises(DuplicateBootstrapError):
        auth_service.bootstrap_first_owner(
            stage5_session,
            user_code="OWNER002",
            name="Second Owner",
            password=NEW_PASSWORD,
            joining_date=date(2026, 11, 29),
            now=TEST_NOW,
        )

    assert stage5_session.scalar(select(func.count()).select_from(models.User)) == 1


@pytest.mark.parametrize("bad_password", ["123", "1234567", "12ab", "abcd", "１２３４", ""])
def test_bootstrap_rejects_invalid_numeric_passwords(stage5_session, bad_password):
    with pytest.raises(PasswordPolicyError):
        auth_service.bootstrap_first_owner(
            stage5_session,
            user_code="OWNER001",
            name="Shop Owner",
            password=bad_password,
            joining_date=date(2026, 11, 29),
            now=TEST_NOW,
        )

    assert stage5_session.scalar(select(func.count()).select_from(models.User)) == 0


@pytest.mark.parametrize("valid_password", ["4829", "12345", "121299"])
def test_bootstrap_accepts_four_to_six_digit_passwords(stage5_session, valid_password):
    result = auth_service.bootstrap_first_owner(
        stage5_session,
        user_code="OWNER001",
        name="Shop Owner",
        password=valid_password,
        joining_date=date(2026, 11, 29),
        now=TEST_NOW,
    )
    assert result.user_id > 0


def test_owner_must_confirm_recovery_key_before_login(stage5_session):
    result = _bootstrap(stage5_session)

    with pytest.raises(RecoveryKeyNotConfirmedError):
        auth_service.login(
            stage5_session,
            user_code="OWNER001",
            password=STRONG_PASSWORD,
            now=TEST_NOW,
        )

    auth_service.confirm_recovery_key(stage5_session, result.recovery_key, now=TEST_NOW)
    token = auth_service.login(
        stage5_session,
        user_code="OWNER001",
        password=STRONG_PASSWORD,
        now=TEST_NOW,
    )
    assert token.must_change_password is True


def test_login_valid_credentials_and_first_password_change(stage5_session):
    result = _bootstrap(stage5_session)
    token = _confirm_and_login(stage5_session, result.recovery_key)
    owner = stage5_session.get(models.User, token.user_id)

    assert owner is not None
    assert token.must_change_password is True
    assert not has_permission(owner, "users.manage")

    auth_service.change_password(
        stage5_session,
        token,
        current_password=STRONG_PASSWORD,
        new_password=NEW_PASSWORD,
        now=TEST_NOW,
    )

    assert token.must_change_password is False
    assert owner.must_change_password is False
    assert has_permission(owner, "users.manage")


def test_login_rejects_invalid_password_and_audits_each_failure(stage5_session):
    result = _bootstrap(stage5_session)
    auth_service.confirm_recovery_key(stage5_session, result.recovery_key, now=TEST_NOW)

    for _ in range(2):
        with pytest.raises(InvalidCredentialsError):
            auth_service.login(
                stage5_session,
                user_code="OWNER001",
                password="not-the-password",
                now=TEST_NOW,
            )

    owner = stage5_session.get(models.User, result.user_id)
    failures = stage5_session.scalars(
        select(models.AuditLog).where(models.AuditLog.action == "login_failed")
    ).all()
    assert owner is not None and owner.failed_attempts == 2
    assert len(failures) == 2
    assert all("not-the-password" not in (row.old_value or "") for row in failures)
    assert all("not-the-password" not in (row.new_value or "") for row in failures)


def test_five_login_failures_lock_for_five_minutes_and_expiry_restarts_count(stage5_session):
    result = _bootstrap(stage5_session)
    auth_service.confirm_recovery_key(stage5_session, result.recovery_key, now=TEST_NOW)

    for _ in range(5):
        with pytest.raises(InvalidCredentialsError):
            auth_service.login(
                stage5_session,
                user_code="OWNER001",
                password="wrong-password",
                now=TEST_NOW,
            )

    owner = stage5_session.get(models.User, result.user_id)
    assert owner is not None
    assert owner.failed_attempts == 5
    assert owner.locked_until == TEST_NOW + timedelta(minutes=5)

    with pytest.raises(AccountLockedError):
        auth_service.login(
            stage5_session,
            user_code="OWNER001",
            password=STRONG_PASSWORD,
            now=TEST_NOW + timedelta(minutes=1),
        )

    with pytest.raises(InvalidCredentialsError):
        auth_service.login(
            stage5_session,
            user_code="OWNER001",
            password="wrong-after-expiry",
            now=TEST_NOW + timedelta(minutes=5),
        )

    stage5_session.refresh(owner)
    assert owner.failed_attempts == 1
    assert owner.locked_until is None


def test_successful_login_resets_failed_attempts(stage5_session):
    result = _bootstrap(stage5_session)
    auth_service.confirm_recovery_key(stage5_session, result.recovery_key, now=TEST_NOW)
    for _ in range(2):
        with pytest.raises(InvalidCredentialsError):
            auth_service.login(
                stage5_session,
                user_code="OWNER001",
                password="wrong-password",
                now=TEST_NOW,
            )

    auth_service.login(
        stage5_session,
        user_code="OWNER001",
        password=STRONG_PASSWORD,
        now=TEST_NOW,
    )
    owner = stage5_session.get(models.User, result.user_id)
    assert owner is not None
    assert owner.failed_attempts == 0
    assert owner.locked_until is None


def test_inactive_user_is_rejected_and_audited(stage5_session):
    result = _bootstrap(stage5_session)
    owner_token = _confirm_and_login(stage5_session, result.recovery_key)
    auth_service.change_password(
        stage5_session,
        owner_token,
        current_password=STRONG_PASSWORD,
        new_password=NEW_PASSWORD,
        now=TEST_NOW,
    )
    from app.services import user_service

    cashier_id = user_service.create_user(
        stage5_session,
        actor=owner_token,
        user_code="CASH001",
        name="Cashier",
        role_name="Cashier",
        password=NEW_PASSWORD,
        joining_date=date(2026, 11, 29),
    )
    cashier = stage5_session.get(models.User, cashier_id)
    assert cashier is not None
    user_service.set_user_active(
        stage5_session,
        actor=owner_token,
        user_id=cashier_id,
        is_active=False,
    )

    with pytest.raises(InvalidCredentialsError):
        auth_service.login(
            stage5_session,
            user_code="CASH001",
            password=NEW_PASSWORD,
            now=TEST_NOW,
        )

    assert stage5_session.scalar(
        select(func.count()).select_from(models.AuditLog).where(
            models.AuditLog.action == "login_inactive"
        )
    ) == 1


def test_pin_hash_verification_and_lockout_expiry(stage5_session):
    result = _bootstrap(stage5_session)
    token = _confirm_and_login(stage5_session, result.recovery_key)
    auth_service.change_password(
        stage5_session,
        token,
        current_password=STRONG_PASSWORD,
        new_password=NEW_PASSWORD,
        now=TEST_NOW,
    )
    auth_service.set_pin(stage5_session, token, pin="483102", now=TEST_NOW)

    owner = stage5_session.get(models.User, token.user_id)
    assert owner is not None
    assert owner.pin_hash != "483102"
    assert auth_service.verify_pin(stage5_session, token, pin="483102", now=TEST_NOW)

    for _ in range(5):
        with pytest.raises(InvalidCredentialsError):
            auth_service.verify_pin(
                stage5_session,
                token,
                pin="000000",
                now=TEST_NOW,
            )

    stage5_session.refresh(owner)
    assert owner.pin_failed_attempts == 5
    assert owner.pin_locked_until == TEST_NOW + timedelta(minutes=5)
    with pytest.raises(AccountLockedError):
        auth_service.verify_pin(
            stage5_session,
            token,
            pin="483102",
            now=TEST_NOW + timedelta(minutes=1),
        )

    assert auth_service.verify_pin(
        stage5_session,
        token,
        pin="483102",
        now=TEST_NOW + timedelta(minutes=5),
    )
    stage5_session.refresh(owner)
    assert owner.pin_failed_attempts == 0
    assert owner.pin_locked_until is None


@pytest.mark.parametrize("pin", ["12345", "1234567", "１２３４５６", "12a456"])
def test_approval_pin_requires_exactly_six_ascii_digits(pin):
    with pytest.raises(ValueError, match="exactly 6 digits"):
        validate_pin(pin)


def test_recovery_key_resets_password_rotates_and_requires_confirmation(stage5_session):
    initial = _bootstrap(stage5_session)
    auth_service.confirm_recovery_key(stage5_session, initial.recovery_key, now=TEST_NOW)

    rotated_key = auth_service.reset_owner_password_with_recovery_key(
        stage5_session,
        recovery_key=initial.recovery_key,
        target_owner_user_id=initial.user_id,
        new_password=NEW_PASSWORD,
        now=TEST_NOW + timedelta(minutes=1),
    )
    keys = stage5_session.scalars(
        select(models.RecoveryKey).order_by(models.RecoveryKey.id)
    ).all()
    assert len(keys) == 2
    assert keys[0].used_at == TEST_NOW + timedelta(minutes=1)
    assert keys[1].used_at is None
    assert keys[1].key_hash != rotated_key

    with pytest.raises(RecoveryKeyNotConfirmedError):
        auth_service.login(
            stage5_session,
            user_code="OWNER001",
            password=NEW_PASSWORD,
            now=TEST_NOW + timedelta(minutes=1),
        )

    with pytest.raises(RecoveryKeyError):
        auth_service.reset_owner_password_with_recovery_key(
            stage5_session,
            recovery_key=initial.recovery_key,
            target_owner_user_id=initial.user_id,
            new_password=STRONG_PASSWORD,
            now=TEST_NOW + timedelta(minutes=2),
        )

    auth_service.confirm_recovery_key(
        stage5_session,
        rotated_key,
        now=TEST_NOW + timedelta(minutes=2),
    )
    token = auth_service.login(
        stage5_session,
        user_code="OWNER001",
        password=NEW_PASSWORD,
        now=TEST_NOW + timedelta(minutes=2),
    )
    assert token.must_change_password is True


def test_recovery_reset_targets_an_explicit_active_owner(stage5_session):
    from app.services.credential_security import hash_password

    initial = _bootstrap(stage5_session)
    auth_service.confirm_recovery_key(stage5_session, initial.recovery_key, now=TEST_NOW)
    owner_role = stage5_session.query(models.Role).filter_by(name="Owner").one()
    second_owner = models.User(
        user_code="OWNER002",
        name="Second Owner",
        password_hash=hash_password(NEW_PASSWORD),
        role=owner_role,
        joining_date=date(2026, 11, 30),
        must_change_password=False,
    )
    stage5_session.add(second_owner)
    stage5_session.commit()
    original_hash = stage5_session.get(models.User, initial.user_id).password_hash
    second_original_hash = second_owner.password_hash

    replacement_key = auth_service.reset_owner_password_with_recovery_key(
        stage5_session,
        recovery_key=initial.recovery_key,
        target_owner_user_id=second_owner.id,
        new_password=NEW_PASSWORD,
        now=TEST_NOW + timedelta(minutes=1),
    )

    stage5_session.refresh(second_owner)
    first_owner = stage5_session.get(models.User, initial.user_id)
    assert first_owner is not None and first_owner.password_hash == original_hash
    assert second_owner.must_change_password is True
    assert second_owner.password_hash != second_original_hash
    assert replacement_key


def test_recovery_reset_rejects_inactive_or_non_owner_target(stage5_session):
    from app.services.credential_security import hash_password

    initial = _bootstrap(stage5_session)
    auth_service.confirm_recovery_key(stage5_session, initial.recovery_key, now=TEST_NOW)
    cashier_role = stage5_session.query(models.Role).filter_by(name="Cashier").one()
    target = models.User(
        user_code="CASH001",
        name="Cashier",
        password_hash=hash_password(NEW_PASSWORD),
        role=cashier_role,
        joining_date=date(2026, 11, 30),
        must_change_password=False,
    )
    stage5_session.add(target)
    stage5_session.commit()

    with pytest.raises(RecoveryKeyError, match="target must be an active Owner"):
        auth_service.reset_owner_password_with_recovery_key(
            stage5_session,
            recovery_key=initial.recovery_key,
            target_owner_user_id=target.id,
            new_password=NEW_PASSWORD,
            now=TEST_NOW + timedelta(minutes=1),
        )

    target.role = stage5_session.query(models.Role).filter_by(name="Owner").one()
    target.is_active = False
    stage5_session.commit()
    with pytest.raises(RecoveryKeyError, match="target must be an active Owner"):
        auth_service.reset_owner_password_with_recovery_key(
            stage5_session,
            recovery_key=initial.recovery_key,
            target_owner_user_id=target.id,
            new_password=NEW_PASSWORD,
            now=TEST_NOW + timedelta(minutes=2),
        )


def test_recovery_attempts_are_audited_and_locked_until_expiry(stage5_session):
    initial = _bootstrap(stage5_session)
    auth_service.confirm_recovery_key(stage5_session, initial.recovery_key, now=TEST_NOW)
    for attempt in range(5):
        with pytest.raises(RecoveryKeyError):
            auth_service.reset_owner_password_with_recovery_key(
                stage5_session,
                recovery_key="wrong-recovery-key",
                target_owner_user_id=initial.user_id,
                new_password=NEW_PASSWORD,
                now=TEST_NOW + timedelta(seconds=attempt + 1),
            )

    key = stage5_session.scalar(
        select(models.RecoveryKey).where(models.RecoveryKey.used_at.is_(None))
    )
    assert key is not None
    assert key.failed_attempts == 5
    assert key.locked_until == TEST_NOW + timedelta(minutes=5, seconds=5)
    with pytest.raises(AccountLockedError):
        auth_service.reset_owner_password_with_recovery_key(
            stage5_session,
            recovery_key=initial.recovery_key,
            target_owner_user_id=initial.user_id,
            new_password=NEW_PASSWORD,
            now=TEST_NOW + timedelta(minutes=1),
        )
    failures = stage5_session.scalar(
        select(func.count()).select_from(models.AuditLog).where(
            models.AuditLog.action.in_({"owner_recovery_failed", "owner_recovery_locked"})
        )
    )
    assert failures == 6

    rotated = auth_service.reset_owner_password_with_recovery_key(
        stage5_session,
        recovery_key=initial.recovery_key,
        target_owner_user_id=initial.user_id,
        new_password=NEW_PASSWORD,
        now=TEST_NOW + timedelta(minutes=6),
    )
    assert rotated


def test_unknown_user_and_wrong_password_have_identical_login_error(stage5_session):
    initial = _bootstrap(stage5_session)
    auth_service.confirm_recovery_key(stage5_session, initial.recovery_key, now=TEST_NOW)
    messages = []
    for user_code, password in [
        ("OWNER001", "wrong-password"),
        ("MISSING001", "wrong-password"),
    ]:
        with pytest.raises(InvalidCredentialsError) as error:
            auth_service.login(
                stage5_session,
                user_code=user_code,
                password=password,
                now=TEST_NOW,
            )
        messages.append(str(error.value))
    assert messages[0] == messages[1]


def test_password_change_rolls_back_when_success_audit_insert_fails(stage5_session):
    from sqlalchemy import text

    initial = _bootstrap(stage5_session)
    token = _confirm_and_login(stage5_session, initial.recovery_key)
    owner = stage5_session.get(models.User, initial.user_id)
    assert owner is not None
    original_hash = owner.password_hash
    stage5_session.execute(
        text(
            "CREATE TRIGGER fail_password_change_audit BEFORE INSERT ON audit_logs "
            "WHEN NEW.action = 'password_changed' BEGIN "
            "SELECT RAISE(ABORT, 'forced audit insert failure'); END"
        )
    )
    stage5_session.commit()

    with pytest.raises(IntegrityError, match="forced audit insert failure"):
        auth_service.change_password(
            stage5_session,
            token,
            current_password=STRONG_PASSWORD,
            new_password=NEW_PASSWORD,
            now=TEST_NOW + timedelta(minutes=1),
        )

    stage5_session.refresh(owner)
    assert owner.password_hash == original_hash
    assert owner.must_change_password is True
    assert stage5_session.scalar(
        select(func.count()).select_from(models.AuditLog).where(
            models.AuditLog.action == "password_changed"
        )
    ) == 0


def test_session_expires_after_idle_timeout_and_logout_invalidates(stage5_session):
    result = _bootstrap(stage5_session)
    token = _confirm_and_login(stage5_session, result.recovery_key)

    auth_service.validate_session(
        token,
        now=TEST_NOW + timedelta(minutes=4),
        touch=False,
    )
    with pytest.raises(auth_service.SessionExpiredError):
        auth_service.validate_session(token, now=TEST_NOW + timedelta(minutes=5))

    fresh_token = auth_service.login(
        stage5_session,
        user_code="OWNER001",
        password=STRONG_PASSWORD,
        now=TEST_NOW + timedelta(minutes=6),
    )
    auth_service.logout(stage5_session, fresh_token, now=TEST_NOW + timedelta(minutes=7))
    with pytest.raises(auth_service.SessionExpiredError):
        auth_service.validate_session(fresh_token, now=TEST_NOW + timedelta(minutes=7))


def test_service_rejects_invalid_stored_hash(stage5_session):
    result = _bootstrap(stage5_session)
    auth_service.confirm_recovery_key(stage5_session, result.recovery_key, now=TEST_NOW)
    owner = stage5_session.get(models.User, result.user_id)
    assert owner is not None
    stage5_session.execute(
        text("UPDATE users SET password_hash='$argon2id$malformed' WHERE id=:id"),
        {"id": owner.id},
    )
    stage5_session.commit()

    with pytest.raises(InvalidCredentialsError):
        auth_service.login(
            stage5_session,
            user_code="OWNER001",
            password=STRONG_PASSWORD,
            now=TEST_NOW,
        )
