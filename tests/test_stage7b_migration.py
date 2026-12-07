from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import IntegrityError

PROJECT_ROOT = Path(__file__).resolve().parents[1]
STAGE7A1_REVISION = "d4f8b12c6a90"
STAGE7B_BASE_REVISION = "f7a21c4d9e80"
STAGE7B_REVISION = "e6b18a9d72c4"


def _run_alembic(local_app_data: Path, *arguments: str) -> None:
    disposable_path = local_app_data / "ThonmarabuPOS" / "data" / "thonmarabu.db"
    disposable_path.parent.mkdir(parents=True, exist_ok=True)
    environment = os.environ.copy()
    environment["LOCALAPPDATA"] = str(local_app_data)
    environment["THONMARABU_DATABASE_PATH"] = str(disposable_path)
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


def _database_path(local_app_data: Path) -> Path:
    return local_app_data / "ThonmarabuPOS" / "data" / "thonmarabu.db"


def _insert_user(connection, *, user_code: str, role_name: str) -> int:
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
        {"code": user_code, "name": user_code, "role_id": role_id},
    )


def _expect_integrity_error(connection, statement: str, params: dict) -> None:
    savepoint = connection.begin_nested()
    with pytest.raises(IntegrityError):
        connection.execute(text(statement), params)
    savepoint.rollback()


def test_fresh_stage7b_migration_upgrade_schema_and_downgrade(tmp_path):
    local_app_data = tmp_path / "localappdata"
    _run_alembic(local_app_data, "upgrade", STAGE7A1_REVISION)
    _run_alembic(local_app_data, "upgrade", "head")
    database_path = _database_path(local_app_data)
    engine = create_engine(f"sqlite+pysqlite:///{database_path.as_posix()}")

    inspector = inspect(engine)
    assert {
        "billing_settings",
        "discount_policies",
        "bills",
        "bill_items",
        "bill_events",
        "bill_print_attempts",
    } <= set(inspector.get_table_names())
    assert {"uq_bills_bill_uuid", "uq_bills_client_request_uuid"} <= {
        constraint["name"] for constraint in inspector.get_unique_constraints("bills")
    }
    assert {"ix_bills_creator_status", "ix_bills_business_day_status"} <= {
        index["name"] for index in inspector.get_indexes("bills")
    }
    assert {"ck_bill_items_quantity_positive_integer", "ck_bill_items_line_total_consistent"} <= {
        constraint["name"] for constraint in inspector.get_check_constraints("bill_items")
    }
    assert "product_name_ta_snapshot" in {
        column["name"] for column in inspector.get_columns("bill_items")
    }
    with engine.connect() as connection:
        assert connection.scalar(text("SELECT version_num FROM alembic_version")) == STAGE7B_REVISION
        assert connection.scalar(
            text("SELECT max_quantity_per_line FROM billing_settings WHERE id=1")
        ) == 99
        policies = dict(
            connection.execute(
                text(
                    "SELECT roles.name, discount_policies.max_discount_basis_points "
                    "FROM roles JOIN discount_policies ON discount_policies.role_id=roles.id"
                )
            ).all()
        )
        assert policies == {"Cashier": 500, "In-charge": 1000, "Owner": None}
        triggers = set(
            connection.scalars(
                text("SELECT name FROM sqlite_master WHERE type='trigger'")
            ).all()
        )
    assert {
        "bills_context_valid_on_insert",
        "bills_context_immutable",
        "bills_status_transition",
        "bills_no_delete",
        "bill_items_insert_guard",
        "bill_items_update_guard",
        "bill_items_delete_guard",
        "bill_events_no_update",
        "bill_events_no_delete",
        "business_days_close_requires_no_open_shifts_or_held_bills",
        "shifts_close_requires_no_active_bills",
        "discount_policies_role_defaults_insert",
        "discount_policies_role_defaults_update",
        "bill_print_attempts_no_update",
        "bill_print_attempts_no_delete",
    } <= triggers
    engine.dispose()

    _run_alembic(local_app_data, "downgrade", STAGE7A1_REVISION)
    engine = create_engine(f"sqlite+pysqlite:///{database_path.as_posix()}")
    assert not {
        "billing_settings",
        "discount_policies",
        "bills",
        "bill_items",
        "bill_events",
        "bill_print_attempts",
    } & set(inspect(engine).get_table_names())
    with engine.connect() as connection:
        assert connection.scalar(text("SELECT version_num FROM alembic_version")) == STAGE7A1_REVISION
        remaining_triggers = set(
            connection.scalars(
                text("SELECT name FROM sqlite_master WHERE type='trigger'")
            ).all()
        )
    assert "business_days_close_requires_no_open_shifts_or_held_bills" not in remaining_triggers
    assert "business_days_close_requires_no_open_shifts" in remaining_triggers
    assert "shifts_close_requires_no_active_bills" not in remaining_triggers
    engine.dispose()


def test_populated_stage7b_migration_preserves_prior_data_and_enforces_guards(tmp_path):
    local_app_data = tmp_path / "localappdata"
    _run_alembic(local_app_data, "upgrade", STAGE7A1_REVISION)
    database_path = _database_path(local_app_data)
    engine = create_engine(f"sqlite+pysqlite:///{database_path.as_posix()}")
    with engine.begin() as connection:
        owner_id = _insert_user(connection, user_code="OWNER001", role_name="Owner")
        cashier_id = _insert_user(connection, user_code="CASH001", role_name="Cashier")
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
                "(business_day_id, user_id, status, opened_at, opening_cash_paise) "
                "VALUES (:day_id, :cashier_id, 'open', '2026-11-30 01:00:00', 0) "
                "RETURNING id"
            ),
            {"day_id": day_id, "cashier_id": cashier_id},
        )
        category_id = connection.scalar(
            text("INSERT INTO categories (name) VALUES ('Meals') RETURNING id")
        )
        product_id = connection.scalar(
            text(
                "INSERT INTO products "
                "(product_code, name_en, category_id, food_type, current_price_paise) "
                "VALUES ('DISH0001', 'Idli', :category_id, 'veg', 2500) RETURNING id"
            ),
            {"category_id": category_id},
        )
    engine.dispose()

    _run_alembic(local_app_data, "upgrade", "head")
    engine = create_engine(f"sqlite+pysqlite:///{database_path.as_posix()}")
    with engine.begin() as connection:
        bill_id = connection.scalar(
            text(
                "INSERT INTO bills (bill_uuid, client_request_uuid, request_fingerprint, "
                "request_hash_version, created_by_user_id, current_operator_user_id, "
                "business_day_id, shift_id, bill_type) VALUES "
                "('11111111-1111-4111-8111-111111111111', "
                "'22222222-2222-4222-8222-222222222222', :fingerprint, "
                "'canonical-json-v1', :cashier_id, :cashier_id, :day_id, :shift_id, "
                "'counter') RETURNING id"
            ),
            {
                "fingerprint": "a" * 64,
                "cashier_id": cashier_id,
                "day_id": day_id,
                "shift_id": shift_id,
            },
        )
        connection.execute(
            text(
                "INSERT INTO bill_items (bill_id, line_number, product_id, "
                "product_code_snapshot, product_name_snapshot, unit_price_paise, "
                "quantity, line_total_paise) VALUES "
                "(:bill_id, 1, :product_id, 'DISH0001', 'Idli', 2500, 1, 2500)"
            ),
            {"bill_id": bill_id, "product_id": product_id},
        )
        connection.execute(
            text(
                "INSERT INTO bill_events (bill_id, event_sequence, bill_version, "
                "event_type, actor_user_id, event_data, hash_version) VALUES "
                "(:bill_id, 1, 1, 'bill_created', :cashier_id, '{}', 'canonical-json-v1')"
            ),
            {"bill_id": bill_id, "cashier_id": cashier_id},
        )
        _expect_integrity_error(
            connection,
            "UPDATE bills SET discount_input_type='fixed', discount_input_value=1, "
            "discount_actor_user_id=:cashier_id WHERE id=:bill_id",
            {"bill_id": bill_id, "cashier_id": cashier_id},
        )
        _expect_integrity_error(
            connection,
            "UPDATE discount_policies SET max_discount_basis_points=100 "
            "WHERE role_id=(SELECT id FROM roles WHERE name='Owner')",
            {},
        )
        _expect_integrity_error(
            connection,
            "INSERT INTO bills (bill_uuid, client_request_uuid, request_fingerprint, "
            "request_hash_version, created_by_user_id, current_operator_user_id, "
            "business_day_id, shift_id, bill_type) VALUES "
            "('33333333-3333-4333-8333-333333333333', "
            "'44444444-4444-4444-8444-444444444444', :fingerprint, "
            "'canonical-json-v1', :owner_id, :owner_id, :day_id, :shift_id, 'counter')",
            {
                "fingerprint": "b" * 64,
                "owner_id": owner_id,
                "day_id": day_id,
                "shift_id": shift_id,
            },
        )
        _expect_integrity_error(
            connection,
            "INSERT INTO bill_items (bill_id, line_number, product_id, "
            "product_code_snapshot, product_name_snapshot, unit_price_paise, "
            "quantity, line_total_paise) VALUES "
            "(:bill_id, 2, :product_id, 'DISH0001', 'Idli', 2500, 100, 250000)",
            {"bill_id": bill_id, "product_id": product_id},
        )
        _expect_integrity_error(
            connection,
            "UPDATE bill_items SET unit_price_paise=1 WHERE bill_id=:bill_id",
            {"bill_id": bill_id},
        )
        _expect_integrity_error(
            connection,
            "UPDATE bill_events SET reason='edited' WHERE bill_id=:bill_id",
            {"bill_id": bill_id},
        )
        _expect_integrity_error(
            connection,
            "DELETE FROM bill_events WHERE bill_id=:bill_id",
            {"bill_id": bill_id},
        )
        connection.execute(
            text(
                "INSERT INTO bill_print_attempts "
                "(bill_id, actor_user_id, attempt_number, bill_version, is_reprint, printer_name) "
                "VALUES (:bill_id, :cashier_id, 1, 1, 0, 'Test printer')"
            ),
            {"bill_id": bill_id, "cashier_id": cashier_id},
        )
        _expect_integrity_error(
            connection,
            "UPDATE bill_print_attempts SET printer_name='changed' WHERE bill_id=:bill_id",
            {"bill_id": bill_id},
        )
        _expect_integrity_error(
            connection,
            "DELETE FROM bill_print_attempts WHERE bill_id=:bill_id",
            {"bill_id": bill_id},
        )
        connection.execute(
            text("UPDATE bills SET status='held' WHERE id=:bill_id"),
            {"bill_id": bill_id},
        )
        connection.execute(
            text(
                "UPDATE bill_items SET unit_price_paise=2600, line_total_paise=2600, "
                "updated_at='2026-11-30 02:00:00' WHERE bill_id=:bill_id"
            ),
            {"bill_id": bill_id},
        )
        _expect_integrity_error(
            connection,
            "UPDATE bill_items SET product_name_snapshot='Changed' WHERE bill_id=:bill_id",
            {"bill_id": bill_id},
        )
        _expect_integrity_error(
            connection,
            "UPDATE shifts SET status='closed', closed_at='2026-11-30 02:00:00', "
            "closed_by_user_id=:cashier_id, counted_cash_paise=0, expected_cash_paise=0, "
            "cash_difference_paise=0, forced=0 "
            "WHERE id=:shift_id",
            {"cashier_id": cashier_id, "shift_id": shift_id},
        )
        # Exercise the business-day bill trigger independently from its shift guard.
        connection.execute(text("DROP TRIGGER shifts_close_requires_no_active_bills"))
        connection.execute(
            text(
                "UPDATE shifts SET status='closed', closed_at='2026-11-30 02:00:00', "
                "closed_by_user_id=:cashier_id, counted_cash_paise=0, expected_cash_paise=0, "
                "cash_difference_paise=0, forced=0 "
                "WHERE id=:shift_id"
            ),
            {"cashier_id": cashier_id, "shift_id": shift_id},
        )
        _expect_integrity_error(
            connection,
            "UPDATE business_days SET status='closed', closed_at='2026-11-30 03:00:00', "
            "closed_by_user_id=:owner_id WHERE id=:day_id",
            {"owner_id": owner_id, "day_id": day_id},
        )
        connection.execute(
            text(
                """
                CREATE TRIGGER shifts_close_requires_no_active_bills
                BEFORE UPDATE OF status ON shifts
                FOR EACH ROW
                WHEN OLD.status='open' AND NEW.status='closed'
                  AND EXISTS (
                      SELECT 1 FROM bills
                      WHERE shift_id=OLD.id AND status IN ('draft', 'held')
                  )
                BEGIN
                    SELECT RAISE(ABORT, 'shift cannot close while draft or held bills remain');
                END;
                """
            )
        )
        assert connection.scalar(text("SELECT count(*) FROM bills")) == 1
        assert connection.scalar(text("SELECT count(*) FROM bill_items")) == 1
        assert connection.scalar(text("SELECT count(*) FROM bill_events")) == 1
        assert connection.scalar(text("SELECT count(*) FROM bill_print_attempts")) == 1
        assert connection.scalar(
            text("SELECT product_name_ta_snapshot FROM bill_items WHERE bill_id=:bill_id"),
            {"bill_id": bill_id},
        ) is None
    engine.dispose()

    _run_alembic(local_app_data, "downgrade", STAGE7B_BASE_REVISION)
    engine = create_engine(f"sqlite+pysqlite:///{database_path.as_posix()}")
    with engine.connect() as connection:
        assert connection.scalar(text("SELECT version_num FROM alembic_version")) == STAGE7B_BASE_REVISION
        assert connection.scalar(text("SELECT count(*) FROM bills")) == 1
        assert connection.scalar(text("SELECT count(*) FROM bill_items")) == 1
        assert "bill_print_attempts" not in inspect(connection).get_table_names()
        assert "product_name_ta_snapshot" not in {
            column["name"] for column in inspect(connection).get_columns("bill_items")
        }
        reverted_triggers = set(
            connection.scalars(
                text("SELECT name FROM sqlite_master WHERE type='trigger'")
            ).all()
        )
    assert "shifts_close_requires_no_active_bills" not in reverted_triggers
    assert "business_days_close_requires_no_open_shifts_or_held_bills" in reverted_triggers
    engine.dispose()

    _run_alembic(local_app_data, "downgrade", STAGE7A1_REVISION)
    engine = create_engine(f"sqlite+pysqlite:///{database_path.as_posix()}")
    with engine.connect() as connection:
        assert connection.scalar(text("SELECT version_num FROM alembic_version")) == STAGE7A1_REVISION
        assert connection.scalar(text("SELECT count(*) FROM business_days")) == 1
        assert connection.scalar(text("SELECT count(*) FROM shifts")) == 1
        assert connection.scalar(text("SELECT count(*) FROM products")) == 1
        assert connection.scalar(text("SELECT count(*) FROM users")) == 2
    assert not {
        "billing_settings",
        "discount_policies",
        "bills",
        "bill_items",
        "bill_events",
    } & set(inspect(engine).get_table_names())
    engine.dispose()
