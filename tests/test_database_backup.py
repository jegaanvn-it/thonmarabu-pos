from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.pool import NullPool

from app.database import selection
from app.database.backup import (
    InvalidBackupError,
    backup_database,
    restore_database,
)
from app.database.sqlite_pragmas import configure_sqlite_engine
from app.database.startup import prepare_database
from app.services.backup_service import list_encrypted_backups

_KEY = "Blue-brass receipt backup key 2026!"


def test_backup_history_lists_recent_encrypted_files_only(tmp_path):
    older = tmp_path / "older.tmbak"
    newer = tmp_path / "newer.tmbak"
    ignored = tmp_path / "notes.txt"
    older.write_bytes(b"old")
    newer.write_bytes(b"new")
    ignored.write_text("not a backup")
    older_time = 1_700_000_000
    newer_time = older_time + 60
    import os

    os.utime(older, (older_time, older_time))
    os.utime(newer, (newer_time, newer_time))

    assert list_encrypted_backups(directory=tmp_path) == [newer, older]
    assert list_encrypted_backups(directory=tmp_path, limit=1) == [newer]
    assert list_encrypted_backups(directory=tmp_path / "missing") == []
    with pytest.raises(ValueError, match="positive integer"):
        list_encrypted_backups(directory=tmp_path, limit=0)


def _engine(path: Path):
    return configure_sqlite_engine(
        create_engine(
            f"sqlite+pysqlite:///{path.as_posix()}",
            poolclass=NullPool,
        )
    )


def test_sqlite_backup_is_integrity_checked_and_does_not_overwrite_source(tmp_path):
    source = tmp_path / "thonmarabu.db"
    prepare_database(database_path=source)
    engine = _engine(source)
    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE sample (id INTEGER PRIMARY KEY, value TEXT)"))
        connection.execute(text("INSERT INTO sample (value) VALUES ('persisted')"))
    engine.dispose()

    destination = backup_database(
        database_path=source,
        destination_directory=tmp_path / "backups",
        encryption_key=_KEY,
    )

    assert destination.exists()
    assert destination != source
    restored = restore_database(
        backup_path=destination,
        destination_path=tmp_path / "verify.db",
        encryption_key=_KEY,
        active_database_path=source,
        backup_directory=tmp_path / "pre-restore-backups",
    )
    backup_engine = _engine(restored.database_path)
    with backup_engine.connect() as connection:
        assert connection.scalar(text("PRAGMA integrity_check")) == "ok"
        assert connection.scalar(text("SELECT value FROM sample")) == "persisted"
    backup_engine.dispose()


def test_backup_without_explicit_path_uses_remembered_active_database(tmp_path, monkeypatch):
    active_database = tmp_path / "active-development.db"
    decoy_default = tmp_path / "configured-default.db"
    for database, marker in ((active_database, "active"), (decoy_default, "decoy")):
        prepare_database(database_path=database)
        engine = _engine(database)
        with engine.begin() as connection:
            connection.execute(text("CREATE TABLE marker (value TEXT NOT NULL)"))
            connection.execute(text("INSERT INTO marker VALUES (:value)"), {"value": marker})
        engine.dispose()

    selection_path = tmp_path / "config" / "database_path.txt"
    monkeypatch.setattr(selection, "database_selection_file", lambda: selection_path)
    monkeypatch.delenv("THONMARABU_DATABASE_PATH", raising=False)
    selection.remember_database_path(active_database)

    backup = backup_database(
        destination_directory=tmp_path / "backups",
        encryption_key=_KEY,
    )

    restored = restore_database(
        backup_path=backup,
        destination_path=tmp_path / "restored-active.db",
        encryption_key=_KEY,
        active_database_path=active_database,
        backup_directory=tmp_path / "pre-restore-backups",
    )
    engine = _engine(restored.database_path)
    with engine.connect() as connection:
        assert connection.scalar(text("SELECT value FROM marker")) == "active"
    engine.dispose()


def test_backup_environment_override_wins_over_remembered_database(tmp_path, monkeypatch):
    selected_database = tmp_path / "remembered.db"
    environment_database = tmp_path / "environment.db"
    for database, marker in ((selected_database, "remembered"), (environment_database, "env")):
        prepare_database(database_path=database)
        engine = _engine(database)
        with engine.begin() as connection:
            connection.execute(text("CREATE TABLE marker (value TEXT NOT NULL)"))
            connection.execute(text("INSERT INTO marker VALUES (:value)"), {"value": marker})
        engine.dispose()
    selection_path = tmp_path / "config" / "database_path.txt"
    monkeypatch.setattr(selection, "database_selection_file", lambda: selection_path)
    selection.remember_database_path(selected_database)
    monkeypatch.setenv("THONMARABU_DATABASE_PATH", str(environment_database))

    backup = backup_database(
        destination_directory=tmp_path / "backups",
        encryption_key=_KEY,
    )

    restored = restore_database(
        backup_path=backup,
        destination_path=tmp_path / "restored-env.db",
        encryption_key=_KEY,
        active_database_path=environment_database,
        backup_directory=tmp_path / "pre-restore-backups",
    )
    engine = _engine(restored.database_path)
    with engine.connect() as connection:
        assert connection.scalar(text("SELECT value FROM marker")) == "env"
    engine.dispose()


def test_backup_includes_committed_wal_data_without_changing_source_mode(tmp_path):
    source = tmp_path / "wal-source.db"
    prepare_database(database_path=source)
    connection = create_engine(f"sqlite+pysqlite:///{source.as_posix()}")
    with connection.begin() as database:
        assert database.scalar(text("PRAGMA journal_mode=WAL")).casefold() == "wal"
        database.execute(text("CREATE TABLE sample (value TEXT NOT NULL)"))
        database.execute(text("INSERT INTO sample VALUES ('from wal')"))
    connection.dispose()

    backup = backup_database(
        database_path=source,
        destination_directory=tmp_path / "backups",
        encryption_key=_KEY,
    )

    with create_engine(f"sqlite+pysqlite:///{source.as_posix()}").connect() as database:
        assert database.scalar(text("PRAGMA journal_mode")).casefold() == "wal"
    restored = restore_database(
        backup_path=backup,
        destination_path=tmp_path / "restored-wal.db",
        encryption_key=_KEY,
        active_database_path=source,
        backup_directory=tmp_path / "pre-restore-backups",
    )
    with _engine(restored.database_path).connect() as database:
        assert database.scalar(text("SELECT value FROM sample")) == "from wal"


def test_encrypted_backup_restores_to_a_new_database_and_safeguards_active_data(tmp_path):
    active_database = tmp_path / "active.db"
    prepare_database(database_path=active_database)
    engine = _engine(active_database)
    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE sample (value TEXT NOT NULL)"))
        connection.execute(text("INSERT INTO sample VALUES ('active data')"))
    engine.dispose()
    encryption_key = _KEY

    backup = backup_database(
        database_path=active_database,
        destination_directory=tmp_path / "backups",
        encryption_key=encryption_key,
    )

    assert backup.suffix == ".tmbak"
    assert b"active data" not in backup.read_bytes()
    result = restore_database(
        backup_path=backup,
        destination_path=tmp_path / "restored.db",
        encryption_key=encryption_key,
        active_database_path=active_database,
        backup_directory=tmp_path / "pre-restore-backups",
    )

    restored_engine = _engine(result.database_path)
    with restored_engine.connect() as connection:
        assert connection.scalar(text("PRAGMA integrity_check")) == "ok"
        assert connection.scalar(text("SELECT value FROM sample")) == "active data"
    restored_engine.dispose()
    assert result.safety_backup_path is not None
    assert result.safety_backup_path.exists()
    assert result.database_path == (tmp_path / "restored.db").resolve()


def test_wrong_backup_key_does_not_create_a_restore_database(tmp_path):
    source = tmp_path / "source.db"
    prepare_database(database_path=source)
    engine = _engine(source)
    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE sample (value TEXT NOT NULL)"))
        connection.execute(text("INSERT INTO sample VALUES ('keep')"))
    engine.dispose()
    backup = backup_database(
        database_path=source,
        destination_directory=tmp_path / "backups",
        encryption_key="right backup key is sufficiently long",
    )
    destination = tmp_path / "wrong-key-restore.db"

    with pytest.raises(InvalidBackupError, match="key or backup file"):
        restore_database(
            backup_path=backup,
            destination_path=destination,
            encryption_key="wrong backup key also long enough",
            active_database_path=source,
            backup_directory=tmp_path / "pre-restore-backups",
        )

    assert not destination.exists()
    assert not (tmp_path / "pre-restore-backups").exists()


def test_backup_rejects_a_broken_financial_chain_and_removes_partial_file(tmp_path):
    source = tmp_path / "broken-chain.db"
    prepare_database(database_path=source)
    engine = _engine(source)
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO financial_chain "
                "(entity_type, entity_id, payload_json, hash_version, prev_hash, row_hash, created_at) "
                "VALUES ('refund', '404', '{}', 'canonical-json-v1', :genesis, :bad_hash, CURRENT_TIMESTAMP)"
            ),
            {"genesis": "0" * 64, "bad_hash": "1" * 64},
        )
    engine.dispose()

    backup_directory = tmp_path / "backups"
    with pytest.raises(InvalidBackupError, match="financial integrity failed"):
        backup_database(
            database_path=source,
            destination_directory=backup_directory,
            encryption_key=_KEY,
        )

    assert not list(backup_directory.glob("*.tmbak"))


def test_restore_refuses_to_overwrite_existing_destination(tmp_path):
    source = tmp_path / "source.db"
    prepare_database(database_path=source)
    engine = _engine(source)
    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE sample (value TEXT NOT NULL)"))
        connection.execute(text("INSERT INTO sample VALUES ('backup')"))
    engine.dispose()
    backup = backup_database(
        database_path=source,
        destination_directory=tmp_path / "backups",
        encryption_key="backup key of sufficient length",
    )
    destination = tmp_path / "existing.db"
    destination.write_bytes(b"existing user data")

    with pytest.raises(FileExistsError):
        restore_database(
            backup_path=backup,
            destination_path=destination,
            encryption_key="backup key of sufficient length",
            active_database_path=source,
            backup_directory=tmp_path / "pre-restore-backups",
        )

    assert destination.read_bytes() == b"existing user data"
    assert not (tmp_path / "pre-restore-backups").exists()


def test_restore_refuses_to_target_the_active_database_path(tmp_path):
    source = tmp_path / "source.db"
    prepare_database(database_path=source)
    engine = _engine(source)
    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE sample (value TEXT NOT NULL)"))
    engine.dispose()
    backup = backup_database(
        database_path=source,
        destination_directory=tmp_path / "backups",
        encryption_key="backup key of sufficient length",
    )

    with pytest.raises(ValueError, match="existing active database"):
        restore_database(
            backup_path=backup,
            destination_path=source,
            encryption_key="backup key of sufficient length",
            active_database_path=source,
            backup_directory=tmp_path / "pre-restore-backups",
        )

    assert not (tmp_path / "pre-restore-backups").exists()


def test_restore_can_initialize_a_missing_selected_database_path(tmp_path):
    source = tmp_path / "backup-source.db"
    prepare_database(database_path=source)
    backup = backup_database(
        database_path=source,
        destination_directory=tmp_path / "backups",
        encryption_key=_KEY,
    )
    first_run_path = tmp_path / "new-install" / "thonmarabu.db"

    result = restore_database(
        backup_path=backup,
        destination_path=first_run_path,
        encryption_key=_KEY,
        active_database_path=first_run_path,
        backup_directory=tmp_path / "safety-backups",
    )

    assert result.database_path == first_run_path.resolve()
    assert result.safety_backup_path is None
    assert result.database_path.exists()
