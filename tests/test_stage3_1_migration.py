from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.pool import NullPool

from app.database.sqlite_pragmas import configure_sqlite_engine

PROJECT_ROOT = Path(__file__).resolve().parents[1]
STAGE3_REVISION = "7b4676f7a82e"
STAGE31_REVISION = "a91d3f4c6e20"
PASSWORD_HASH_PREFIX = "$argon2id$test-hash"


def _migration_database(local_app_data: Path) -> Path:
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


def _engine(database_path: Path):
    engine = create_engine(
        f"sqlite+pysqlite:///{database_path.as_posix()}",
        poolclass=NullPool,
    )
    configure_sqlite_engine(engine)
    return engine


@pytest.fixture(scope="module")
def migrated_owner_database(tmp_path_factory):
    local_app_data = tmp_path_factory.mktemp("owner-migration-localappdata")
    _run_alembic(local_app_data, "upgrade", STAGE3_REVISION)
    database_path = _migration_database(local_app_data)
    engine = _engine(database_path)
    with engine.begin() as connection:
        connection.execute(text("INSERT INTO roles (name) VALUES ('Owner')"))
    engine.dispose()

    _run_alembic(local_app_data, "upgrade", "head")
    engine = _engine(database_path)
    yield engine
    engine.dispose()


def _insert_owner(connection, user_code: str) -> int:
    result = connection.execute(
        text(
            "INSERT INTO users "
            "(user_code, name, password_hash, role_id, joining_date) "
            "VALUES (:code, :name, :password_hash, "
            "(SELECT id FROM roles WHERE name='Owner'), :joining_date)"
        ),
        {
            "code": user_code,
            "name": "Shop Owner",
            "password_hash": PASSWORD_HASH_PREFIX,
            "joining_date": "2026-11-29",
        },
    )
    return result.lastrowid


def test_empty_users_table_accepts_first_owner(migrated_owner_database):
    with migrated_owner_database.connect() as connection:
        transaction = connection.begin()
        _insert_owner(connection, "OWNER001")
        assert connection.scalar(text("SELECT count(*) FROM users")) == 1
        transaction.rollback()


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE users SET is_active=0 WHERE user_code='OWNER001'",
        (
            "UPDATE users SET role_id=(SELECT id FROM roles WHERE name='Cashier') "
            "WHERE user_code='OWNER001'"
        ),
    ],
    ids=["disable-last-active-owner", "demote-last-active-owner"],
)
def test_last_active_owner_cannot_be_disabled_or_demoted(
    migrated_owner_database, statement
):
    with migrated_owner_database.connect() as connection:
        transaction = connection.begin()
        connection.execute(
            text("INSERT INTO roles (name) VALUES ('Cashier') ON CONFLICT(name) DO NOTHING")
        )
        _insert_owner(connection, "OWNER001")

        with pytest.raises(IntegrityError, match="last active Owner"):
            connection.execute(text(statement))
        transaction.rollback()


def test_one_owner_can_be_disabled_while_another_remains_active(migrated_owner_database):
    with migrated_owner_database.connect() as connection:
        transaction = connection.begin()
        _insert_owner(connection, "OWNER001")
        _insert_owner(connection, "OWNER002")
        connection.execute(
            text("UPDATE users SET is_active=0 WHERE user_code='OWNER001'")
        )
        assert connection.scalar(
            text("SELECT count(*) FROM users WHERE is_active=1 AND role_id="
                 "(SELECT id FROM roles WHERE name='Owner')")
        ) == 1

        with pytest.raises(IntegrityError, match="last active Owner"):
            connection.execute(
                text("UPDATE users SET is_active=0 WHERE user_code='OWNER002'")
            )
        transaction.rollback()


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE roles SET name='Root' WHERE name='Owner'",
        "DELETE FROM roles WHERE name='Owner'",
    ],
    ids=["rename-owner-role", "delete-owner-role"],
)
def test_owner_role_cannot_be_renamed_or_deleted(migrated_owner_database, statement):
    with migrated_owner_database.connect() as connection:
        transaction = connection.begin()
        with pytest.raises(IntegrityError, match="Owner role"):
            connection.execute(text(statement))
        transaction.rollback()


def test_migrations_upgrade_and_downgrade_safely_with_populated_data(tmp_path):
    local_app_data = tmp_path / "localappdata"
    _run_alembic(local_app_data, "upgrade", STAGE3_REVISION)
    database_path = _migration_database(local_app_data)
    engine = _engine(database_path)
    with engine.begin() as connection:
        connection.execute(text("INSERT INTO roles (name) VALUES ('Owner')"))
        connection.execute(
            text(
                "INSERT INTO users (user_code, name, password_hash, role_id) "
                "VALUES ('OWNER001', 'Shop Owner', :password_hash, "
                "(SELECT id FROM roles WHERE name='Owner'))"
            ),
            {"password_hash": PASSWORD_HASH_PREFIX},
        )
    engine.dispose()

    _run_alembic(local_app_data, "upgrade", "head")
    engine = _engine(database_path)
    inspector = inspect(engine)
    assert {"categories", "products", "price_history"}.issubset(
        set(inspector.get_table_names())
    )
    product_foreign_keys = inspector.get_foreign_keys("products")
    assert any(
        key["constrained_columns"] == ["category_id"]
        and key["referred_table"] == "categories"
        for key in product_foreign_keys
    )
    history_foreign_keys = inspector.get_foreign_keys("price_history")
    assert any(
        key["constrained_columns"] == ["product_id"]
        and key["referred_table"] == "products"
        for key in history_foreign_keys
    )
    assert any(
        key["constrained_columns"] == ["changed_by"]
        and key["referred_table"] == "users"
        for key in history_foreign_keys
    )
    assert {
        "ix_products_category_id",
        "ix_products_is_active",
        "ix_products_is_available",
    }.issubset({index["name"] for index in inspector.get_indexes("products")})
    assert {"ix_categories_sort_order", "ix_categories_is_active"}.issubset(
        {index["name"] for index in inspector.get_indexes("categories")}
    )
    assert {
        "ix_price_history_product_id",
        "ix_price_history_changed_by",
        "ix_price_history_effective_from",
    }.issubset({index["name"] for index in inspector.get_indexes("price_history")})
    product_checks = {
        constraint["name"] for constraint in inspector.get_check_constraints("products")
    }
    assert "ck_products_price_integer_nonnegative" in product_checks
    history_checks = {
        constraint["name"]
        for constraint in inspector.get_check_constraints("price_history")
    }
    assert {
        "ck_price_history_old_price_integer_nonnegative",
        "ck_price_history_new_price_integer_nonnegative",
        "ck_price_history_reason_non_empty",
    }.issubset(history_checks)
    with engine.begin() as connection:
        original = connection.execute(
            text("SELECT user_code, joining_date FROM users WHERE user_code='OWNER001'")
        ).one()
        assert original.user_code == "OWNER001"
        assert original.joining_date is not None
        columns = {column["name"]: column for column in inspector.get_columns("users")}
        assert columns["joining_date"]["default"] is None

        connection.execute(
            text("INSERT INTO categories (name) VALUES ('Meals')")
        )
        connection.execute(
            text(
                "INSERT INTO products "
                "(product_code, name_en, category_id, food_type, current_price_paise) "
                "VALUES ('DISH0001', 'Idli', "
                "(SELECT id FROM categories WHERE name='Meals'), 'veg', 2500)"
            )
        )
        savepoint = connection.begin_nested()
        try:
            with pytest.raises(IntegrityError):
                connection.execute(
                    text(
                        "INSERT INTO products "
                        "(product_code, name_en, category_id, food_type, current_price_paise) "
                        "VALUES ('DISHBAD', 'Invalid Category', 999, 'veg', 100)"
                    )
                )
        finally:
            savepoint.rollback()
        savepoint = connection.begin_nested()
        try:
            with pytest.raises(IntegrityError):
                connection.execute(
                    text(
                        "INSERT INTO products "
                        "(product_code, name_en, category_id, food_type, current_price_paise) "
                        "VALUES ('DISHNEG', 'Negative Price', "
                        "(SELECT id FROM categories WHERE name='Meals'), 'veg', -1)"
                    )
                )
        finally:
            savepoint.rollback()
        savepoint = connection.begin_nested()
        try:
            with pytest.raises(IntegrityError):
                connection.execute(
                    text(
                        "INSERT INTO products "
                        "(product_code, name_en, category_id, food_type, current_price_paise) "
                        "VALUES ('DISHDEC', 'Fractional Price', "
                        "(SELECT id FROM categories WHERE name='Meals'), 'veg', 1.5)"
                    )
                )
        finally:
            savepoint.rollback()
        connection.execute(
            text(
                "INSERT INTO price_history "
                "(product_id, old_price_paise, new_price_paise, changed_by, reason) "
                "VALUES ((SELECT id FROM products WHERE product_code='DISH0001'), "
                "2400, 2500, (SELECT id FROM users WHERE user_code='OWNER001'), "
                "'Menu price update')"
            )
        )
        savepoint = connection.begin_nested()
        try:
            with pytest.raises(IntegrityError, match="cannot be deleted"):
                connection.execute(text("DELETE FROM price_history"))
        finally:
            savepoint.rollback()
    engine.dispose()

    _run_alembic(local_app_data, "downgrade", STAGE31_REVISION)
    engine = _engine(database_path)
    inspector = inspect(engine)
    tables = set(inspector.get_table_names())
    assert "users" in tables and "roles" in tables
    assert not {"categories", "products", "price_history"} & tables
    with engine.connect() as connection:
        assert connection.scalar(
            text("SELECT count(*) FROM users WHERE user_code='OWNER001'")
        ) == 1
        trigger_names = set(
            connection.scalars(
                text("SELECT name FROM sqlite_master WHERE type='trigger'")
            ).all()
        )
        assert "users_keep_one_active_owner" in trigger_names
        assert "price_history_no_delete" not in trigger_names
    engine.dispose()

    _run_alembic(local_app_data, "downgrade", "base")
    engine = _engine(database_path)
    remaining_tables = set(inspect(engine).get_table_names())
    assert not {"roles", "role_permissions", "users"} & remaining_tables
    with engine.connect() as connection:
        triggers = connection.scalar(
            text("SELECT count(*) FROM sqlite_master WHERE type='trigger'")
        )
        assert triggers == 0
    engine.dispose()
