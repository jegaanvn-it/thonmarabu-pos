from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.pool import NullPool

from app.services.permissions import SRS_ROLE_PERMISSIONS

PROJECT_ROOT = Path(__file__).resolve().parents[1]
STAGE4_REVISION = "c84b1e6ad921"
STAGE5_REVISION = "d5e1b4c7a230"


def _db_path(local_app_data: Path) -> Path:
    return local_app_data / "ThonmarabuPOS" / "data" / "thonmarabu.db"


def _run_alembic(local_app_data: Path, *arguments: str) -> None:
    environment = os.environ.copy()
    environment["LOCALAPPDATA"] = str(local_app_data)
    completed = subprocess.run(
        [sys.executable, "-m", "alembic", *arguments],
        cwd=PROJECT_ROOT,
        env=environment,
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 0, (
        f"Alembic {' '.join(arguments)} failed.\n"
        f"stdout:\n{completed.stdout}\nstderr:\n{completed.stderr}"
    )


def _engine(path: Path):
    from app.database.sqlite_pragmas import configure_sqlite_engine

    engine = create_engine(f"sqlite+pysqlite:///{path.as_posix()}", poolclass=NullPool)
    configure_sqlite_engine(engine)
    return engine


def test_stage5_migration_preserves_existing_users_and_seeds_rbac(tmp_path):
    local_app_data = tmp_path / "localappdata"
    _run_alembic(local_app_data, "upgrade", STAGE4_REVISION)
    database_path = _db_path(local_app_data)
    engine = _engine(database_path)
    with engine.begin() as connection:
        connection.execute(text("INSERT INTO roles (name) VALUES ('Owner')"))
        connection.execute(
            text(
                "INSERT INTO users "
                "(user_code, name, password_hash, role_id, joining_date, must_change_password) "
                "VALUES ('OWNER001', 'Shop Owner', '$argon2id$legacy-test', "
                "(SELECT id FROM roles WHERE name='Owner'), '2026-11-29', 0)"
            )
        )
    engine.dispose()

    _run_alembic(local_app_data, "upgrade", "head")
    engine = _engine(database_path)
    inspector = inspect(engine)
    assert {"audit_logs", "recovery_keys"}.issubset(set(inspector.get_table_names()))
    assert {
        "ix_audit_logs_user_id",
        "ix_audit_logs_action",
        "ix_audit_logs_entity",
        "ix_audit_logs_created_at",
    }.issubset({index["name"] for index in inspector.get_indexes("audit_logs")})
    audit_user_fk = inspector.get_foreign_keys("audit_logs")
    assert any(
        key["constrained_columns"] == ["user_id"]
        and key["referred_table"] == "users"
        and key["options"].get("ondelete") == "SET NULL"
        for key in audit_user_fk
    )
    assert "uq_recovery_keys_one_unused" in {
        index["name"] for index in inspector.get_indexes("recovery_keys")
    }
    user_columns = {column["name"] for column in inspector.get_columns("users")}
    assert {
        "approval_pin_hash",
        "failed_login_attempts",
        "locked_until",
        "approval_pin_failed_attempts",
        "approval_pin_locked_until",
        "must_change_password",
    }.issubset(user_columns)
    with engine.connect() as connection:
        saved_user = connection.execute(
            text("SELECT user_code, must_change_password FROM users WHERE user_code='OWNER001'")
        ).one()
        assert saved_user == ("OWNER001", 0)
        role_rows = connection.execute(
            text(
                "SELECT roles.name, role_permissions.permission_code "
                "FROM roles JOIN role_permissions ON role_permissions.role_id=roles.id"
            )
        ).all()
        actual = {name: set() for name in SRS_ROLE_PERMISSIONS}
        for name, code in role_rows:
            if name in actual:
                actual[name].add(code)
        assert actual == {name: set(codes) for name, codes in SRS_ROLE_PERMISSIONS.items()}

        trigger_names = set(
            connection.scalars(
                text("SELECT name FROM sqlite_master WHERE type='trigger'")
            ).all()
        )
        assert {"audit_logs_no_update", "audit_logs_no_delete"}.issubset(trigger_names)
        connection.execute(
            text(
                "INSERT INTO audit_logs "
                "(user_id, action, entity, entity_id, created_at, prev_hash, row_hash) "
                "VALUES (NULL, 'test', 'test', '1', CURRENT_TIMESTAMP, "
                ":prev_hash, :row_hash)"
            ),
            {"prev_hash": "0" * 64, "row_hash": "1" * 64},
        )
        with pytest.raises(IntegrityError):
            savepoint = connection.begin_nested()
            connection.execute(text("UPDATE audit_logs SET action='tampered' WHERE id=1"))
        savepoint.rollback()
        savepoint = connection.begin_nested()
        with pytest.raises(IntegrityError):
            connection.execute(text("DELETE FROM audit_logs WHERE id=1"))
        savepoint.rollback()
    engine.dispose()

    _run_alembic(local_app_data, "downgrade", STAGE4_REVISION)
    engine = _engine(database_path)
    remaining_tables = set(inspect(engine).get_table_names())
    assert "users" in remaining_tables
    assert "audit_logs" not in remaining_tables
    assert "recovery_keys" not in remaining_tables
    with engine.connect() as connection:
        assert connection.scalar(
            text("SELECT count(*) FROM users WHERE user_code='OWNER001'")
        ) == 1
    engine.dispose()
