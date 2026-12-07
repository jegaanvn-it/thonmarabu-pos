from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import IntegrityError

PROJECT_ROOT = Path(__file__).resolve().parents[1]
STAGE6_1_REVISION = "b7a5c102d649"
STAGE7A_REVISION = "a37d9c6e1b50"
STAGE7A_1_REVISION = "d4f8b12c6a90"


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


def _run_alembic_expect_failure(
    local_app_data: Path,
    *arguments: str,
) -> subprocess.CompletedProcess:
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
    assert completed.returncode != 0, (
        f"Alembic {' '.join(arguments)} unexpectedly succeeded."
    )
    return completed


def _database_path(local_app_data: Path) -> Path:
    return local_app_data / "ThonmarabuPOS" / "data" / "thonmarabu.db"


def _insert_user(connection, *, code: str, role_name: str) -> int:
    role_id = connection.scalar(
        text("SELECT id FROM roles WHERE name=:name"),
        {"name": role_name},
    )
    assert role_id is not None
    return connection.scalar(
        text(
            "INSERT INTO users "
            "(user_code, name, password_hash, role_id, joining_date) "
            "VALUES (:code, :name, '$argon2id$test', :role_id, '2026-11-30') "
            "RETURNING id"
        ),
        {"code": code, "name": code, "role_id": role_id},
    )


def test_fresh_stage7a_migration_upgrade_and_downgrade(tmp_path):
    local_app_data = tmp_path / "localappdata"
    _run_alembic(local_app_data, "upgrade", STAGE6_1_REVISION)
    _run_alembic(local_app_data, "upgrade", STAGE7A_1_REVISION)
    database_path = _database_path(local_app_data)
    engine = create_engine(f"sqlite+pysqlite:///{database_path.as_posix()}")

    inspector = inspect(engine)
    assert {"business_days", "shifts"} <= set(inspector.get_table_names())
    assert inspector.get_indexes("business_days")
    assert inspector.get_indexes("shifts")
    with engine.connect() as connection:
        assert connection.scalar(
            text("SELECT version_num FROM alembic_version")
        ) == STAGE7A_1_REVISION
        columns = {column["name"] for column in inspect(engine).get_columns("shifts")}
        assert {
            "opening_cash_paise",
            "counted_cash_paise",
            "forced",
        } <= columns
        assert any(
            index["name"] == "uq_business_days_business_date" and index["unique"]
            for index in inspect(engine).get_indexes("business_days")
        )
        triggers = set(
            connection.scalars(
                text("SELECT name FROM sqlite_master WHERE type='trigger'")
            ).all()
        )
    assert {
        "business_days_no_delete",
        "business_days_opening_fields_immutable",
        "business_days_closed_immutable",
        "business_days_close_requires_no_open_shifts",
        "shifts_open_requires_active_business_day",
        "shifts_identity_immutable",
        "shifts_no_delete",
        "shifts_closed_immutable",
        "shifts_manager_close_requires_reason",
        "shifts_opening_cash_required",
        "shifts_close_requires_cash_and_force_evidence",
    } <= triggers
    engine.dispose()

    # Direct 7A.1 downgrade must restore the pre-existing Stage 7A shift guards.
    _run_alembic(local_app_data, "downgrade", STAGE7A_REVISION)
    engine = create_engine(f"sqlite+pysqlite:///{database_path.as_posix()}")
    with engine.connect() as connection:
        assert connection.scalar(
            text("SELECT version_num FROM alembic_version")
        ) == STAGE7A_REVISION
        restored_triggers = set(
            connection.scalars(
                text("SELECT name FROM sqlite_master WHERE type='trigger'")
            ).all()
        )
    assert {
        "shifts_open_requires_active_business_day",
        "shifts_identity_immutable",
        "shifts_no_delete",
        "shifts_closed_immutable",
        "shifts_manager_close_requires_reason",
        "shifts_status_transition",
    } <= restored_triggers
    assert "shifts_opening_cash_required" not in restored_triggers
    engine.dispose()

    _run_alembic(local_app_data, "upgrade", STAGE7A_1_REVISION)
    _run_alembic(local_app_data, "downgrade", STAGE6_1_REVISION)
    engine = create_engine(f"sqlite+pysqlite:///{database_path.as_posix()}")
    assert not {"business_days", "shifts"} & set(inspect(engine).get_table_names())
    with engine.connect() as connection:
        assert connection.scalar(
            text(
                "SELECT count(*) FROM role_permissions "
                "WHERE permission_code IN ('day.open', 'shift.close_other')"
            )
        ) == 0
    engine.dispose()


def test_populated_stage7a_migration_preserves_existing_rows_and_enforces_rules(
    tmp_path,
):
    local_app_data = tmp_path / "localappdata"
    _run_alembic(local_app_data, "upgrade", STAGE6_1_REVISION)
    database_path = _database_path(local_app_data)
    engine = create_engine(f"sqlite+pysqlite:///{database_path.as_posix()}")
    with engine.begin() as connection:
        owner_id = _insert_user(connection, code="OWNER001", role_name="Owner")
        cashier_id = _insert_user(connection, code="CASH001", role_name="Cashier")
        category_id = connection.scalar(
            text("INSERT INTO categories (name) VALUES ('Meals') RETURNING id")
        )
        connection.execute(
            text(
                "INSERT INTO products "
                "(product_code, name_en, category_id, food_type, current_price_paise) "
                "VALUES ('DISH0001', 'Idli', :category_id, 'veg', 2500)"
            ),
            {"category_id": category_id},
        )
    engine.dispose()


    _run_alembic(local_app_data, "upgrade", STAGE7A_1_REVISION)
    engine = create_engine(f"sqlite+pysqlite:///{database_path.as_posix()}")
    with engine.begin() as connection:
        assert connection.scalar(text("SELECT count(*) FROM users")) == 2
        assert connection.scalar(text("SELECT count(*) FROM products")) == 1
        assert connection.scalar(
            text(
                "SELECT count(*) FROM role_permissions "
                "WHERE role_id=(SELECT id FROM roles WHERE name='Owner') "
                "AND permission_code='day.open'"
            )
        ) == 1
        assert connection.scalar(
            text(
                "SELECT count(*) FROM role_permissions "
                "WHERE role_id=(SELECT id FROM roles WHERE name='In-charge') "
                "AND permission_code='shift.close_other'"
            )
        ) == 1
        day_id = connection.scalar(
            text(
                "INSERT INTO business_days "
                "(business_date, status, opened_by_user_id, opened_at) "
                "VALUES ('2026-11-30', 'open', :owner_id, "
                "'2026-11-30 00:00:00') RETURNING id"
            ),
            {"owner_id": owner_id},
        )
        connection.execute(
            text(
                "INSERT INTO shifts "
                "(business_day_id, user_id, status, opened_at, opening_cash_paise) "
                "VALUES (:day_id, :cashier_id, 'open', '2026-11-30 01:00:00', 0)"
            ),
            {"day_id": day_id, "cashier_id": cashier_id},
        )

        for statement, params in (
            (
                (
                    "INSERT INTO business_days "
                    "(business_date, status, opened_by_user_id, opened_at) "
                    "VALUES ('2026-12-01', 'open', :owner_id, '2026-12-01 00:00:00')"
                ),
                {"owner_id": owner_id},
            ),
            (
                (
                    "INSERT INTO shifts "
                    "(business_day_id, user_id, status, opened_at, opening_cash_paise) "
                    "VALUES (:day_id, :cashier_id, 'open', '2026-11-30 02:00:00', 0)"
                ),
                {"day_id": day_id, "cashier_id": cashier_id},
            ),
            (
                (
                    "UPDATE business_days SET status='closed', closed_at='2026-11-30 "
                    "03:00:00', closed_by_user_id=:owner_id WHERE id=:day_id"
                ),
                {"owner_id": owner_id, "day_id": day_id},
            ),
            (
                (
                    "UPDATE shifts SET status='closed', closed_at='2026-11-30 03:00:00', "
                    "closed_by_user_id=:owner_id, close_reason='' WHERE business_day_id=:day_id"
                ),
                {"owner_id": owner_id, "day_id": day_id},
            ),
        ):
            savepoint = connection.begin_nested()
            with pytest.raises(IntegrityError):
                connection.execute(text(statement), params)
            savepoint.rollback()

        connection.execute(
            text(
                "UPDATE shifts SET status='closed', closed_at='2026-11-30 03:00:00', "
                "closed_by_user_id=:cashier_id, counted_cash_paise=0, forced=0 "
                "WHERE business_day_id=:day_id"
            ),
            {"cashier_id": cashier_id, "day_id": day_id},
        )
        connection.execute(
            text(
                "UPDATE business_days SET status='closed', closed_at='2026-11-30 "
                "04:00:00', closed_by_user_id=:owner_id WHERE id=:day_id"
            ),
            {"owner_id": owner_id, "day_id": day_id},
        )
        for statement in (
            "DELETE FROM shifts WHERE business_day_id=:day_id",
            "DELETE FROM business_days WHERE id=:day_id",
            (
                "UPDATE shifts SET closed_at='2026-11-30 05:00:00' "
                "WHERE business_day_id=:day_id"
            ),
            (
                "UPDATE business_days SET status='open', closed_at=NULL, "
                "closed_by_user_id=NULL WHERE id=:day_id"
            ),
        ):
            savepoint = connection.begin_nested()
            with pytest.raises(IntegrityError):
                connection.execute(text(statement), {"day_id": day_id})
            savepoint.rollback()
    engine.dispose()

    _run_alembic(local_app_data, "downgrade", STAGE6_1_REVISION)
    engine = create_engine(f"sqlite+pysqlite:///{database_path.as_posix()}")
    with engine.connect() as connection:
        assert connection.scalar(text("SELECT count(*) FROM users")) == 2
        assert connection.scalar(text("SELECT count(*) FROM products")) == 1
    assert not {"business_days", "shifts"} & set(inspect(engine).get_table_names())
    engine.dispose()


def test_stage7a1_upgrade_and_downgrade_preserve_populated_stage7a_rows(tmp_path):
    local_app_data = tmp_path / "localappdata"
    _run_alembic(local_app_data, "upgrade", STAGE7A_REVISION)
    database_path = _database_path(local_app_data)
    engine = create_engine(f"sqlite+pysqlite:///{database_path.as_posix()}")
    with engine.begin() as connection:
        owner_id = _insert_user(connection, code="OWNER001", role_name="Owner")
        cashier_id = _insert_user(connection, code="CASH001", role_name="Cashier")
        second_cashier_id = _insert_user(connection, code="CASH002", role_name="Cashier")
        manager_id = _insert_user(connection, code="INCH001", role_name="In-charge")
        day_id = connection.scalar(
            text(
                "INSERT INTO business_days "
                "(business_date, status, opened_by_user_id, opened_at) "
                "VALUES ('2026-11-30', 'open', :owner_id, '2026-11-30 00:00:00') "
                "RETURNING id"
            ),
            {"owner_id": owner_id},
        )
        shift_id = connection.scalar(
            text(
                "INSERT INTO shifts "
                "(business_day_id, user_id, status, opened_at) "
                "VALUES (:day_id, :cashier_id, 'open', '2026-11-30 01:00:00') "
                "RETURNING id"
            ),
            {"day_id": day_id, "cashier_id": cashier_id},
        )
        legacy_manager_shift_id = connection.scalar(
            text(
                "INSERT INTO shifts "
                "(business_day_id, user_id, status, opened_at, closed_at, "
                "closed_by_user_id, close_reason) "
                "VALUES (:day_id, :cashier_id, 'closed', '2026-11-30 02:00:00', "
                "'2026-11-30 03:00:00', :manager_id, 'Legacy manager closure') "
                "RETURNING id"
            ),
            {
                "day_id": day_id,
                "cashier_id": second_cashier_id,
                "manager_id": manager_id,
            },
        )
    engine.dispose()

    _run_alembic(local_app_data, "upgrade", STAGE7A_1_REVISION)
    engine = create_engine(f"sqlite+pysqlite:///{database_path.as_posix()}")
    with engine.begin() as connection:
        assert connection.scalar(
            text("SELECT version_num FROM alembic_version")
        ) == STAGE7A_1_REVISION
        shift = connection.execute(
            text(
                "SELECT business_day_id, user_id, status, opening_cash_paise, "
                "counted_cash_paise, forced FROM shifts WHERE id=:id"
            ),
            {"id": shift_id},
        ).one()
        assert tuple(shift) == (day_id, cashier_id, "open", None, None, 0)
        legacy_manager_shift = connection.execute(
            text(
                "SELECT status, counted_cash_paise, forced FROM shifts WHERE id=:id"
            ),
            {"id": legacy_manager_shift_id},
        ).one()
        assert tuple(legacy_manager_shift) == ("closed", None, 1)
        for column, value in (("opening_cash_paise", -1), ("counted_cash_paise", 1.5)):
            savepoint = connection.begin_nested()
            with pytest.raises(IntegrityError):
                connection.execute(
                    text(f"UPDATE shifts SET {column}=:value WHERE id=:id"),
                    {"value": value, "id": shift_id},
                )
            savepoint.rollback()
        trigger_names = set(
            connection.scalars(
                text("SELECT name FROM sqlite_master WHERE type='trigger'")
            ).all()
        )
        assert "shifts_opening_cash_required" in trigger_names
        assert "shifts_close_requires_cash_and_force_evidence" in trigger_names
    engine.dispose()

    _run_alembic(local_app_data, "downgrade", STAGE7A_REVISION)
    engine = create_engine(f"sqlite+pysqlite:///{database_path.as_posix()}")
    with engine.connect() as connection:
        assert connection.scalar(
            text("SELECT version_num FROM alembic_version")
        ) == STAGE7A_REVISION
        assert connection.scalar(text("SELECT count(*) FROM business_days")) == 1
        assert connection.scalar(text("SELECT count(*) FROM shifts")) == 2
        shift_columns = {column["name"] for column in inspect(engine).get_columns("shifts")}
        assert not {"opening_cash_paise", "counted_cash_paise", "forced"} & shift_columns
        trigger_names = set(
            connection.scalars(
                text("SELECT name FROM sqlite_master WHERE type='trigger'")
            ).all()
        )
    assert {
        "shifts_open_requires_active_business_day",
        "shifts_identity_immutable",
        "shifts_no_delete",
        "shifts_closed_immutable",
        "shifts_manager_close_requires_reason",
        "shifts_status_transition",
    } <= trigger_names
    engine.dispose()


def test_stage7a1_refuses_duplicate_historical_dates_without_partial_changes(tmp_path):
    local_app_data = tmp_path / "localappdata"
    _run_alembic(local_app_data, "upgrade", STAGE7A_REVISION)
    database_path = _database_path(local_app_data)
    engine = create_engine(f"sqlite+pysqlite:///{database_path.as_posix()}")
    with engine.begin() as connection:
        owner_id = _insert_user(connection, code="OWNER001", role_name="Owner")
        for opened_at, closed_at in (
            ("2026-11-30 00:00:00", "2026-11-30 01:00:00"),
            ("2026-11-30 02:00:00", "2026-11-30 03:00:00"),
        ):
            connection.execute(
                text(
                    "INSERT INTO business_days "
                    "(business_date, status, opened_by_user_id, opened_at, "
                    "closed_by_user_id, closed_at) VALUES "
                    "('2026-11-30', 'closed', :owner_id, :opened_at, :owner_id, :closed_at)"
                ),
                {"owner_id": owner_id, "opened_at": opened_at, "closed_at": closed_at},
            )
    engine.dispose()

    result = _run_alembic_expect_failure(
        local_app_data,
        "upgrade",
        STAGE7A_1_REVISION,
    )
    assert "duplicate rows already exist" in result.stderr
    engine = create_engine(f"sqlite+pysqlite:///{database_path.as_posix()}")
    with engine.connect() as connection:
        assert connection.scalar(
            text("SELECT version_num FROM alembic_version")
        ) == STAGE7A_REVISION
        assert connection.scalar(text("SELECT count(*) FROM business_days")) == 2
        columns = {column["name"] for column in inspect(engine).get_columns("shifts")}
        assert not {"opening_cash_paise", "counted_cash_paise", "forced"} & columns
        index_names = {index["name"] for index in inspect(engine).get_indexes("business_days")}
        assert "ix_business_days_business_date" in index_names
        assert "uq_business_days_business_date" not in index_names
    engine.dispose()
