from __future__ import annotations

import argparse
import getpass
import os
import secrets
import sqlite3
import urllib.parse
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from argon2.low_level import Type, hash_secret_raw
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.core.config import settings
from app.database.selection import get_database_path
from app.database.sqlite_pragmas import configure_sqlite

_BACKUP_MAGIC = b"TMPSBK01"
_SALT_BYTES = 16
_NONCE_BYTES = 12
_MIN_KEY_LENGTH = 14


class InvalidBackupError(ValueError):
    """Raised when an encrypted backup is malformed or cannot be authenticated."""


@dataclass(frozen=True)
class RestoreResult:
    database_path: Path
    safety_backup_path: Path | None


@dataclass(frozen=True)
class BackupVerificationResult:
    backup_path: Path
    revision: str
    financial_entries: int
    audit_entries: int


def _derive_backup_key(secret: str, salt: bytes) -> bytes:
    if not isinstance(secret, str) or len(secret) < _MIN_KEY_LENGTH:
        raise ValueError(f"Backup encryption key must be at least {_MIN_KEY_LENGTH} characters.")
    return hash_secret_raw(
        secret=secret.encode("utf-8"),
        salt=salt,
        time_cost=3,
        memory_cost=64 * 1024,
        parallelism=2,
        hash_len=32,
        type=Type.ID,
    )


def _readonly_connection(path: Path) -> sqlite3.Connection:
    quoted = urllib.parse.quote(path.resolve().as_posix(), safe="/:")
    connection = sqlite3.connect(f"file:{quoted}?mode=ro", uri=True, timeout=30)
    connection.execute("PRAGMA query_only=ON")
    return connection


def _snapshot_bytes(source_path: Path) -> bytes:
    if not source_path.is_file():
        raise FileNotFoundError(f"database not found: {source_path}")
    source = _readonly_connection(source_path)
    snapshot = sqlite3.connect(":memory:", timeout=30)
    try:
        source.backup(snapshot)
        _verify_sqlite_connection(snapshot)
        return snapshot.serialize()
    finally:
        snapshot.close()
        source.close()


def _verify_sqlite_connection(connection: sqlite3.Connection) -> None:
    integrity = connection.execute("PRAGMA integrity_check").fetchone()
    if integrity is None or integrity[0] != "ok":
        raise sqlite3.DatabaseError("SQLite integrity check failed")
    if connection.execute("PRAGMA foreign_key_check").fetchone() is not None:
        raise sqlite3.DatabaseError("SQLite foreign-key check failed")


def _encrypt_snapshot(snapshot: bytes, encryption_key: str) -> bytes:
    salt = secrets.token_bytes(_SALT_BYTES)
    nonce = secrets.token_bytes(_NONCE_BYTES)
    key = _derive_backup_key(encryption_key, salt)
    return _BACKUP_MAGIC + salt + nonce + AESGCM(key).encrypt(nonce, snapshot, _BACKUP_MAGIC)


def _decrypt_snapshot(backup_path: Path, encryption_key: str) -> bytes:
    encrypted = backup_path.read_bytes()
    header_size = len(_BACKUP_MAGIC) + _SALT_BYTES + _NONCE_BYTES
    if len(encrypted) <= header_size + 16 or not encrypted.startswith(_BACKUP_MAGIC):
        raise InvalidBackupError("Backup file is not a supported encrypted POS backup.")
    offset = len(_BACKUP_MAGIC)
    salt = encrypted[offset : offset + _SALT_BYTES]
    offset += _SALT_BYTES
    nonce = encrypted[offset : offset + _NONCE_BYTES]
    ciphertext = encrypted[header_size:]
    try:
        key = _derive_backup_key(encryption_key, salt)
        return AESGCM(key).decrypt(nonce, ciphertext, _BACKUP_MAGIC)
    except InvalidTag as error:
        raise InvalidBackupError("The key or backup file is invalid.") from error


def _connection_from_snapshot(snapshot: bytes) -> sqlite3.Connection:
    connection = sqlite3.connect(":memory:", timeout=30)
    # The online backup image inherits the source's WAL header. In-memory
    # deserialization has no WAL sidecar, so normalize this copy only.
    normalized_snapshot = bytearray(snapshot)
    if normalized_snapshot[:16] != b"SQLite format 3\x00":
        connection.close()
        raise InvalidBackupError("Backup does not contain a valid SQLite database image.")
    normalized_snapshot[18:20] = b"\x01\x01"
    connection.deserialize(bytes(normalized_snapshot))
    connection.execute("PRAGMA foreign_keys=ON")
    _verify_sqlite_connection(connection)
    return connection


def _assert_current_schema(connection: sqlite3.Connection) -> str:
    objects = {
        row[0]
        for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='alembic_version'"
        )
    }
    if not objects:
        raise InvalidBackupError("Backup has no Alembic revision; it was not restored.")
    revisions = tuple(
        row[0] for row in connection.execute("SELECT version_num FROM alembic_version")
    )
    if len(revisions) != 1:
        raise InvalidBackupError(
            "Backup has an invalid Alembic revision state; it was not restored."
        )

    from alembic.config import Config
    from alembic.script import ScriptDirectory

    project_root = Path(__file__).resolve().parents[2]
    scripts = ScriptDirectory.from_config(Config(str(project_root / "alembic.ini")))
    heads = scripts.get_heads()
    if len(heads) != 1 or revisions[0] != heads[0]:
        raise InvalidBackupError(
            f"Backup revision {revisions[0]} is unsupported by this build; it was not restored."
        )
    return str(revisions[0])


def _verify_financial_chain(connection: sqlite3.Connection) -> None:
    table_present = connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='financial_chain'"
    ).fetchone()
    if table_present is None:
        raise InvalidBackupError("Backup has no financial integrity chain; it was not restored.")
    probe = sqlite3.connect(":memory:", timeout=30)
    try:
        probe.deserialize(connection.serialize())
        configure_sqlite(probe)
        engine = create_engine("sqlite+pysqlite://", creator=lambda: probe)
        try:
            from app.services.financial_integrity_service import verify_chain

            with Session(engine) as session:
                failure = verify_chain(session)
            if failure is not None:
                raise InvalidBackupError(
                    f"Backup financial integrity failed at row {failure.row_id}; it was not restored."
                )
        finally:
            engine.dispose()
    finally:
        try:
            probe.close()
        except sqlite3.ProgrammingError:
            pass


def backup_database(
    *,
    database_path: Path | None = None,
    destination_directory: Path | None = None,
    encryption_key: str,
) -> Path:
    """Create a verified encrypted SQLite online backup without changing the source."""
    source_path = (database_path or get_database_path()).expanduser().resolve()
    if not source_path.is_file():
        raise FileNotFoundError(f"database not found: {source_path}")
    target_dir = destination_directory or settings.backup_dir
    target_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    target_path = target_dir / f"thonmarabu-{stamp}-{uuid4().hex[:8]}.tmbak"
    encrypted = _encrypt_snapshot(_snapshot_bytes(source_path), encryption_key)
    with target_path.open("xb") as stream:
        stream.write(encrypted)
        stream.flush()
        os.fsync(stream.fileno())
    verification_connection: sqlite3.Connection | None = None
    try:
        verified_snapshot = _decrypt_snapshot(target_path, encryption_key)
        verification_connection = _connection_from_snapshot(verified_snapshot)
        _assert_current_schema(verification_connection)
        _verify_financial_chain(verification_connection)
    except Exception:
        target_path.unlink(missing_ok=True)
        raise
    finally:
        if verification_connection is not None:
            verification_connection.close()
    return target_path


def restore_database(
    *,
    backup_path: Path,
    destination_path: Path,
    encryption_key: str,
    active_database_path: Path | None = None,
    backup_directory: Path | None = None,
) -> RestoreResult:
    """Restore only into a new file, after preserving the currently active database."""
    backup_path = backup_path.expanduser().resolve()
    destination_path = destination_path.expanduser().resolve()
    active_path = (active_database_path or get_database_path()).expanduser().resolve()
    if destination_path == active_path and active_path.exists():
        raise ValueError(
            "Restore cannot replace an existing active database; choose a new path."
        )
    if destination_path == backup_path:
        raise ValueError("Restore destination must be different from the backup file.")
    if destination_path.exists():
        raise FileExistsError(f"restore destination already exists: {destination_path}")
    if not backup_path.is_file():
        raise FileNotFoundError(f"backup not found: {backup_path}")

    snapshot = _decrypt_snapshot(backup_path, encryption_key)
    memory = _connection_from_snapshot(snapshot)
    try:
        _assert_current_schema(memory)
        _verify_financial_chain(memory)
        safety_backup: Path | None = None
        if active_path.exists():
            if not active_path.is_file():
                raise IsADirectoryError(f"active database is not a file: {active_path}")
            safety_backup = backup_database(
                database_path=active_path,
                destination_directory=backup_directory,
                encryption_key=encryption_key,
            )

        destination_path.parent.mkdir(parents=True, exist_ok=True)
        with destination_path.open("xb"):
            pass
        target: sqlite3.Connection | None = sqlite3.connect(destination_path, timeout=30)
        try:
            configure_sqlite(target)
            memory.backup(target)
            _verify_sqlite_connection(target)
            target.commit()
            target.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        except Exception:
            target.close()
            target = None
            destination_path.unlink(missing_ok=True)
            for sidecar in (Path(f"{destination_path}-wal"), Path(f"{destination_path}-shm")):
                sidecar.unlink(missing_ok=True)
            raise
        finally:
            if target is not None:
                target.close()
        return RestoreResult(destination_path, safety_backup)
    finally:
        memory.close()


def verify_backup(*, backup_path: Path, encryption_key: str) -> BackupVerificationResult:
    """Decrypt and verify SQLite, Alembic, financial-chain, and audit-chain integrity."""
    resolved = backup_path.expanduser().resolve()
    if not resolved.is_file():
        raise FileNotFoundError(f"backup not found: {resolved}")
    snapshot = _decrypt_snapshot(resolved, encryption_key)
    memory = _connection_from_snapshot(snapshot)
    try:
        revision = _assert_current_schema(memory)
        _verify_financial_chain(memory)
        financial_count = int(
            memory.execute("SELECT COUNT(*) FROM financial_chain").fetchone()[0]
        )
        audit_table = memory.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='audit_logs'"
        ).fetchone()
        audit_count = 0
        if audit_table is not None:
            probe = sqlite3.connect(":memory:", timeout=30)
            try:
                probe.deserialize(memory.serialize())
                configure_sqlite(probe)
                engine = create_engine("sqlite+pysqlite://", creator=lambda: probe)
                try:
                    from app.services import audit_service

                    with Session(engine) as session:
                        audit_failure = audit_service.verify_chain(session)
                    if audit_failure is not None:
                        raise InvalidBackupError(
                            f"Backup audit integrity failed at row {audit_failure.id}."
                        )
                    audit_count = int(
                        memory.execute("SELECT COUNT(*) FROM audit_logs").fetchone()[0]
                    )
                finally:
                    engine.dispose()
            finally:
                try:
                    probe.close()
                except sqlite3.ProgrammingError:
                    pass
        return BackupVerificationResult(
            backup_path=resolved,
            revision=revision,
            financial_entries=financial_count,
            audit_entries=audit_count,
        )
    finally:
        memory.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Create or restore encrypted POS backups.")
    subparsers = parser.add_subparsers(dest="operation", required=True)
    backup_parser = subparsers.add_parser("backup", help="create an encrypted backup")
    backup_parser.add_argument("--destination-directory", type=Path, default=None)
    restore_parser = subparsers.add_parser("restore", help="restore to a new database file")
    restore_parser.add_argument("backup", type=Path)
    restore_parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    encryption_key = getpass.getpass("Backup encryption key: ")
    if args.operation == "backup":
        print(
            backup_database(
                destination_directory=args.destination_directory,
                encryption_key=encryption_key,
            )
        )
    else:
        result = restore_database(
            backup_path=args.backup,
            destination_path=args.destination,
            encryption_key=encryption_key,
        )
        print(result.database_path)
        if result.safety_backup_path is not None:
            print(f"Pre-restore backup: {result.safety_backup_path}")


if __name__ == "__main__":
    main()
