from __future__ import annotations

import hashlib
import sqlite3
from pathlib import Path

import pytest
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.pool import NullPool

from app.database.sqlite_pragmas import configure_sqlite_engine
from app.database.startup import (
    DatabaseMigrationStateError,
    inspect_existing_database,
    prepare_database,
)


def _engine(path: Path):
    engine = create_engine(
        f"sqlite+pysqlite:///{path.as_posix()}",
        poolclass=NullPool,
    )
    return configure_sqlite_engine(engine)


def test_first_run_migrates_new_database_without_creating_default_owner(tmp_path):
    database_path = tmp_path / "localappdata" / "ThonmarabuPOS" / "data" / "thonmarabu.db"
    assert not database_path.exists()

    prepare_database(database_path=database_path)

    engine = _engine(database_path)
    assert {"users", "bills", "bill_events", "business_days", "shifts"} <= set(
        inspect(engine).get_table_names()
    )
    with engine.connect() as connection:
        assert connection.scalar(text("SELECT version_num FROM alembic_version")) == (
            "e6b18a9d72c4"
        )
        assert connection.scalar(text("SELECT count(*) FROM users")) == 0
        assert connection.scalar(text("PRAGMA foreign_keys")) == 1
        assert connection.scalar(text("PRAGMA journal_mode")).casefold() == "wal"
        assert connection.scalar(text("PRAGMA synchronous")) == 2
        assert connection.scalar(text("PRAGMA busy_timeout")) == 30000
    engine.dispose()


def test_existing_unversioned_database_is_not_migrated_or_replaced(tmp_path):
    database_path = tmp_path / "existing.db"
    engine = _engine(database_path)
    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE sentinel (value TEXT NOT NULL)"))
        connection.execute(text("INSERT INTO sentinel VALUES ('keep me')"))
    engine.dispose()

    with pytest.raises(DatabaseMigrationStateError, match="not auto-migrated"):
        prepare_database(database_path=database_path)

    engine = _engine(database_path)
    with engine.connect() as connection:
        assert connection.scalar(text("SELECT value FROM sentinel")) == "keep me"
        assert "alembic_version" not in inspect(connection).get_table_names()
    engine.dispose()


def test_empty_unversioned_database_is_inspected_read_only(tmp_path):
    database_path = tmp_path / "empty.db"
    with sqlite3.connect(database_path) as connection:
        connection.execute("PRAGMA journal_mode=DELETE")
    before = hashlib.sha256(database_path.read_bytes()).hexdigest()

    with pytest.raises(DatabaseMigrationStateError, match="empty SQLite file") as error:
        prepare_database(database_path=database_path)

    after = hashlib.sha256(database_path.read_bytes()).hexdigest()
    inspection = error.value.inspection
    assert inspection.is_empty_sqlite_file
    assert inspection.current_revision is None
    assert inspection.schema_objects == ()
    assert before == after
    assert inspect_existing_database(database_path).journal_mode == "delete"


def test_existing_head_database_is_verified_without_running_upgrade(tmp_path, monkeypatch):
    database_path = tmp_path / "existing-head.db"
    prepare_database(database_path=database_path)

    def unexpected_upgrade(*_args, **_kwargs):
        raise AssertionError("existing databases must not be auto-upgraded")

    monkeypatch.setattr("app.database.startup.command.upgrade", unexpected_upgrade)
    prepare_database(database_path=database_path)


def test_file_created_between_check_and_claim_is_not_migrated(tmp_path, monkeypatch):
    database_path = tmp_path / "raced.db"
    original_open = Path.open

    def create_existing_file(path, mode="r", *args, **kwargs):
        if path == database_path and mode == "xb":
            with sqlite3.connect(path) as connection:
                connection.execute("CREATE TABLE sentinel (value TEXT)")
                connection.execute("INSERT INTO sentinel VALUES ('preserve')")
            raise FileExistsError(path)
        return original_open(path, mode, *args, **kwargs)

    monkeypatch.setattr(Path, "open", create_existing_file)

    with pytest.raises(DatabaseMigrationStateError, match="not auto-migrated"):
        prepare_database(database_path=database_path)

    inspection = inspect_existing_database(database_path)
    assert "table:sentinel" in inspection.schema_objects
    assert "table:alembic_version" not in inspection.schema_objects
