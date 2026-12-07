from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError

PROJECT_ROOT = Path(__file__).resolve().parents[1]
STAGE5_1_REVISION = "e31c5b7a9d42"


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


def test_catalog_safety_migration_adds_and_reverses_missing_database_rules(tmp_path):
    local_app_data = tmp_path / "localappdata"
    _run_alembic(local_app_data, "upgrade", STAGE5_1_REVISION)
    database_path = (
        local_app_data / "ThonmarabuPOS" / "data" / "thonmarabu.db"
    )
    engine = create_engine(f"sqlite+pysqlite:///{database_path.as_posix()}")
    with engine.begin() as connection:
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
        empty_category_id = connection.scalar(
            text("INSERT INTO categories (name) VALUES ('Empty') RETURNING id")
        )
    engine.dispose()

    _run_alembic(local_app_data, "upgrade", "head")
    engine = create_engine(f"sqlite+pysqlite:///{database_path.as_posix()}")
    with engine.connect() as connection:
        triggers = set(
            connection.scalars(
                text("SELECT name FROM sqlite_master WHERE type='trigger'")
            ).all()
        )
        assert "categories_no_delete" in triggers
        assert "products_no_delete" in triggers
        assert connection.scalar(
            text(
                "SELECT count(*) FROM role_permissions "
                "WHERE permission_code='catalog.view'"
            )
        ) == 3
        for statement, parameters in (
            ("DELETE FROM categories WHERE id=:id", {"id": empty_category_id}),
            ("DELETE FROM products WHERE product_code='DISH0001'", {}),
        ):
            savepoint = connection.begin_nested()
            with pytest.raises(IntegrityError):
                connection.execute(text(statement), parameters)
            savepoint.rollback()
    engine.dispose()

    _run_alembic(local_app_data, "downgrade", STAGE5_1_REVISION)
    engine = create_engine(f"sqlite+pysqlite:///{database_path.as_posix()}")
    with engine.begin() as connection:
        triggers = set(
            connection.scalars(
                text("SELECT name FROM sqlite_master WHERE type='trigger'")
            ).all()
        )
        assert "categories_no_delete" not in triggers
        assert "products_no_delete" in triggers
        assert connection.scalar(
            text(
                "SELECT count(*) FROM role_permissions "
                "WHERE permission_code='catalog.view'"
            )
        ) == 0
        connection.execute(
            text("DELETE FROM categories WHERE id=:id"),
            {"id": empty_category_id},
        )
        with pytest.raises(IntegrityError):
            connection.execute(text("DELETE FROM products WHERE product_code='DISH0001'"))
    engine.dispose()
