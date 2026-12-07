from datetime import UTC, date, datetime, timedelta

import pytest
from argon2 import PasswordHasher, Type
from sqlalchemy import create_engine, event, text
from sqlalchemy.exc import IntegrityError, StatementError
from sqlalchemy.orm import Session

from app import models
from app.database.base import Base

TEST_HASHER = PasswordHasher(time_cost=1, memory_cost=1024, parallelism=1)
ARGON2ID_HASH = TEST_HASHER.hash("test-password")
ARGON2I_HASH = PasswordHasher(
    time_cost=1,
    memory_cost=1024,
    parallelism=1,
    type=Type.I,
).hash("test-password")


def _model(name: str):
    assert hasattr(models, name), f"app.models must export {name}"
    return getattr(models, name)


@pytest.fixture
def db_session():
    engine = create_engine("sqlite+pysqlite:///:memory:")

    @event.listens_for(engine, "connect")
    def enable_foreign_keys(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    Base.metadata.create_all(engine)
    with Session(engine) as session:
        yield session
    engine.dispose()


def _user(role, **overrides):
    values = {
        "user_code": "CASH001",
        "name": "Counter Cashier",
        "password_hash": ARGON2ID_HASH,
        "role": role,
        "joining_date": date(2026, 11, 29),
    }
    values.update(overrides)
    return _model("User")(**values)


def test_auth_models_are_registered_and_exported():
    expected = {"Role": "roles", "RolePermission": "role_permissions", "User": "users"}
    missing_exports = sorted(name for name in expected if not hasattr(models, name))
    missing_tables = sorted(set(expected.values()) - set(Base.metadata.tables))

    assert not missing_exports, f"Missing model exports: {missing_exports}"
    assert not missing_tables, f"Missing auth tables in metadata: {missing_tables}"


def test_user_defaults_and_role_permission_relationships(db_session):
    Role = _model("Role")
    RolePermission = _model("RolePermission")

    role = Role(name="Cashier")
    permission = RolePermission(permission_code="create_bill", role=role)
    user = _user(role)
    db_session.add_all([permission, user])
    db_session.commit()

    assert user.role is role
    assert role.users == [user]
    assert permission.role is role
    assert role.permissions == [permission]
    assert user.is_active is True
    assert user.must_change_password is True
    assert user.failed_login_attempts == 0
    assert user.approval_pin_failed_attempts == 0
    assert user.approval_pin_hash is None
    assert user.approval_pin_locked_until is None
    assert user.joining_date == date(2026, 11, 29)
    assert user.created_at is not None
    assert user.updated_at is not None


def test_auth_timestamps_round_trip_as_utc_aware_values(db_session):
    role = _model("Role")(name="Owner")
    locked_until = datetime(2026, 11, 30, 12, 30, tzinfo=UTC)
    user = _user(
        role,
        approval_pin_hash=ARGON2ID_HASH,
        locked_until=locked_until,
        approval_pin_locked_until=locked_until,
    )
    db_session.add(user)
    db_session.commit()
    user_id = user.id
    db_session.expire_all()

    loaded = db_session.get(_model("User"), user_id)

    assert loaded is not None
    assert loaded.locked_until == locked_until
    assert loaded.approval_pin_locked_until == locked_until
    assert loaded.created_at.utcoffset() == timedelta(0)
    assert loaded.updated_at.utcoffset() == timedelta(0)


def test_naive_lock_timestamps_are_rejected(db_session):
    role = _model("Role")(name="Cashier")
    db_session.add(role)
    db_session.flush()
    user = _user(role, locked_until=datetime(2026, 11, 30, 12, 30))
    db_session.add(user)

    with pytest.raises(StatementError, match="timezone-aware"):
        db_session.flush()


def test_user_code_is_unique(db_session):
    role = _model("Role")(name="Cashier")
    db_session.add(role)
    db_session.flush()
    db_session.add_all([_user(role), _user(role, name="Second Cashier")])

    with pytest.raises(IntegrityError):
        db_session.flush()


def test_role_name_is_unique(db_session):
    Role = _model("Role")
    db_session.add_all([Role(name="Cashier"), Role(name="Cashier")])

    with pytest.raises(IntegrityError):
        db_session.flush()


def test_role_permission_is_unique_per_role(db_session):
    Role = _model("Role")
    RolePermission = _model("RolePermission")
    role = Role(name="Cashier")
    db_session.add(role)
    db_session.flush()
    db_session.add_all(
        [
            RolePermission(role_id=role.id, permission_code="create_bill"),
            RolePermission(role_id=role.id, permission_code="create_bill"),
        ]
    )

    with pytest.raises(IntegrityError):
        db_session.flush()


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("password_hash", "plaintext-password"),
        ("password_hash", "$argon2id$malformed"),
        ("approval_pin_hash", "1234"),
        ("approval_pin_hash", ARGON2I_HASH),
    ],
)
def test_credentials_reject_non_argon2id_values(db_session, field, value):
    role = _model("Role")(name="Cashier")
    db_session.add(role)
    db_session.flush()

    with pytest.raises(ValueError, match="valid Argon2id"):
        _user(role, **{field: value})


def test_valid_approval_pin_hash_is_accepted(db_session):
    role = _model("Role")(name="Owner")
    user = _user(role, approval_pin_hash=ARGON2ID_HASH)
    db_session.add(user)
    db_session.commit()

    assert user.approval_pin_hash == ARGON2ID_HASH


@pytest.mark.parametrize("credential", ["plaintext-password", "$ARGON2ID$not-a-hash"])
def test_database_rejects_plaintext_and_wrong_case_hash_prefix(db_session, credential):
    role = _model("Role")(name="Cashier")
    db_session.add(role)
    db_session.flush()

    with pytest.raises(IntegrityError):
        db_session.execute(
            text(
                "INSERT INTO users "
                "(user_code, name, password_hash, role_id, joining_date) "
                "VALUES (:user_code, :name, :password_hash, :role_id, :joining_date)"
            ),
            {
                "user_code": "RAW001",
                "name": "Raw SQL User",
                "password_hash": credential,
                "role_id": role.id,
                "joining_date": "2026-11-29",
            },
        )


@pytest.mark.parametrize("field", ["failed_login_attempts", "approval_pin_failed_attempts"])
def test_failed_attempt_counters_cannot_be_negative(db_session, field):
    role = _model("Role")(name="Cashier")
    db_session.add(role)
    db_session.flush()
    db_session.add(_user(role, **{field: -1}))

    with pytest.raises(IntegrityError):
        db_session.flush()


def test_approval_pin_lock_state_requires_a_pin_hash(db_session):
    role = _model("Role")(name="Cashier")
    db_session.add(role)
    db_session.flush()
    db_session.add(_user(role, approval_pin_failed_attempts=1))

    with pytest.raises(IntegrityError):
        db_session.flush()


def test_user_role_foreign_key_restricts_role_deletion(db_session):
    role = _model("Role")(name="Cashier")
    db_session.add(role)
    db_session.flush()
    db_session.add(_user(role))
    db_session.commit()

    db_session.delete(role)
    with pytest.raises(IntegrityError):
        db_session.flush()


def test_user_role_foreign_key_rejects_missing_role(db_session):
    User = _model("User")
    user = User(
        user_code="CASH001",
        name="Counter Cashier",
        password_hash=ARGON2ID_HASH,
        role_id=999,
        joining_date=date(2026, 11, 29),
    )
    db_session.add(user)

    with pytest.raises(IntegrityError):
        db_session.flush()


def test_user_requires_an_explicit_joining_date(db_session):
    User = _model("User")
    role = _model("Role")(name="Cashier")
    db_session.add(role)
    db_session.flush()
    db_session.add(
        User(
            user_code="CASH002",
            name="Counter Cashier",
            password_hash=ARGON2ID_HASH,
            role=role,
        )
    )

    with pytest.raises(IntegrityError):
        db_session.flush()


def test_stage5_user_aliases_reuse_existing_auth_columns(db_session):
    role = _model("Role")(name="Owner")
    locked_until = datetime(2026, 11, 30, 12, 30, tzinfo=UTC)
    user = _user(
        role,
        pin_hash=ARGON2ID_HASH,
        failed_attempts=3,
        pin_failed_attempts=2,
        pin_locked_until=locked_until,
    )
    db_session.add(user)
    db_session.commit()
    db_session.expire_all()
    loaded = db_session.get(_model("User"), user.id)

    assert loaded is not None
    assert loaded.pin_hash == loaded.approval_pin_hash == ARGON2ID_HASH
    assert loaded.failed_attempts == loaded.failed_login_attempts == 3
    assert loaded.pin_failed_attempts == loaded.approval_pin_failed_attempts == 2
    assert loaded.pin_locked_until == loaded.approval_pin_locked_until == locked_until


def test_users_are_disabled_instead_of_deleted(db_session):
    role = _model("Role")(name="Cashier")
    db_session.add(role)
    db_session.flush()
    user = _user(role)
    db_session.add(user)
    db_session.commit()

    db_session.delete(user)
    with pytest.raises(IntegrityError):
        db_session.flush()


def test_role_deletion_cascades_permissions(db_session):
    Role = _model("Role")
    RolePermission = _model("RolePermission")
    role = Role(name="Temporary")
    permission = RolePermission(permission_code="test_permission", role=role)
    db_session.add(permission)
    db_session.commit()
    key = (role.id, permission.permission_code)

    db_session.delete(role)
    db_session.commit()

    assert db_session.get(RolePermission, key) is None


def test_role_permission_rejects_missing_role(db_session):
    RolePermission = _model("RolePermission")
    db_session.add(RolePermission(role_id=999, permission_code="create_bill"))

    with pytest.raises(IntegrityError):
        db_session.flush()
