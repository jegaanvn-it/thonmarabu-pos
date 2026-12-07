from __future__ import annotations

import sqlite3
import urllib.parse
from dataclasses import dataclass
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory

from app.core.config import settings


class DatabaseMigrationStateError(RuntimeError):
    """An existing database is not at the code's migration head."""

    def __init__(
        self,
        inspection: ExistingDatabaseInspection | str,
        expected_head: str | None = None,
    ) -> None:
        if isinstance(inspection, ExistingDatabaseInspection):
            if expected_head is None:
                raise ValueError("expected_head is required with a database inspection")
            self.inspection: ExistingDatabaseInspection | None = inspection
            self.expected_head = expected_head
            message = _explain_database_state(inspection, expected_head)
        else:
            self.inspection = None
            self.expected_head = expected_head
            message = inspection
        super().__init__(message)


@dataclass(frozen=True)
class ExistingDatabaseInspection:
    path: Path
    integrity: str | None
    journal_mode: str | None
    application_id: int | None
    user_version: int | None
    schema_version: int | None
    page_count: int | None
    schema_objects: tuple[str, ...]
    alembic_versions: tuple[str, ...]
    inspection_error: str | None = None

    @property
    def current_revision(self) -> str | None:
        return self.alembic_versions[0] if len(self.alembic_versions) == 1 else None

    @property
    def is_empty_sqlite_file(self) -> bool:
        return (
            self.integrity == "ok"
            and self.page_count in {0, 1}
            and not self.schema_objects
            and not self.alembic_versions
        )


def _read_only_uri(path: Path) -> str:
    return f"file:{urllib.parse.quote(path.resolve().as_posix(), safe='/:')}?mode=ro"


def inspect_existing_database(path: Path) -> ExistingDatabaseInspection:
    """Inspect an existing SQLite file without changing its journal or other pragmas."""
    resolved = path.resolve()
    try:
        connection = sqlite3.connect(_read_only_uri(resolved), uri=True, timeout=30)
    except sqlite3.Error as error:
        return ExistingDatabaseInspection(
            path=resolved,
            integrity=None,
            journal_mode=None,
            application_id=None,
            user_version=None,
            schema_version=None,
            page_count=None,
            schema_objects=(),
            alembic_versions=(),
            inspection_error=str(error),
        )

    try:
        connection.execute("PRAGMA query_only=ON")
        journal_mode = str(connection.execute("PRAGMA journal_mode").fetchone()[0])
        application_id = int(connection.execute("PRAGMA application_id").fetchone()[0])
        user_version = int(connection.execute("PRAGMA user_version").fetchone()[0])
        schema_version = int(connection.execute("PRAGMA schema_version").fetchone()[0])
        page_count = int(connection.execute("PRAGMA page_count").fetchone()[0])
        integrity = str(connection.execute("PRAGMA integrity_check").fetchone()[0])
        rows = connection.execute(
            "SELECT type, name FROM sqlite_master "
            "WHERE name NOT LIKE 'sqlite_%' ORDER BY type, name"
        ).fetchall()
        schema_objects = tuple(f"{kind}:{name}" for kind, name in rows)
        alembic_versions: tuple[str, ...] = ()
        if any(name == "alembic_version" for _kind, name in rows):
            alembic_versions = tuple(
                str(row[0])
                for row in connection.execute(
                    "SELECT version_num FROM alembic_version ORDER BY version_num"
                ).fetchall()
            )
        return ExistingDatabaseInspection(
            path=resolved,
            integrity=integrity,
            journal_mode=journal_mode,
            application_id=application_id,
            user_version=user_version,
            schema_version=schema_version,
            page_count=page_count,
            schema_objects=schema_objects,
            alembic_versions=alembic_versions,
        )
    except sqlite3.Error as error:
        return ExistingDatabaseInspection(
            path=resolved,
            integrity=None,
            journal_mode=None,
            application_id=None,
            user_version=None,
            schema_version=None,
            page_count=None,
            schema_objects=(),
            alembic_versions=(),
            inspection_error=str(error),
        )
    finally:
        connection.close()


def _explain_database_state(inspection: ExistingDatabaseInspection, expected_head: str) -> str:
    if inspection.inspection_error:
        return (
            f"The existing database at {inspection.path} could not be safely inspected "
            f"read-only ({inspection.inspection_error}). It was not migrated."
        )
    if inspection.is_empty_sqlite_file:
        return (
            f"The existing database at {inspection.path} is an empty SQLite file "
            "(no schema objects or application rows). It has no Alembic "
            f"revision; this build expects {expected_head}. The file was not auto-migrated "
            "or modified. "
            "Unversioned files are never auto-migrated. Choose a separate new database "
            "for development, or exit."
        )
    if inspection.current_revision is None:
        objects = ", ".join(inspection.schema_objects[:8]) or "none readable"
        return (
            f"The existing database at {inspection.path} has no single valid Alembic "
            f"revision (found {len(inspection.schema_objects)} schema objects: {objects}). "
            f"This build expects {expected_head}. The file was not auto-migrated or "
            "modified. "
            "Unversioned files are never auto-migrated. Choose a separate new database, "
            "or exit."
        )
    return (
        f"The existing database at {inspection.path} is at revision "
        f"{inspection.current_revision}; this build expects {expected_head}. "
        "The file was not auto-migrated or modified. Choose another database or exit."
    )


def _database_url(path: Path) -> str:
    return f"sqlite+pysqlite:///{path.resolve().as_posix()}"


def _alembic_config(database_path: Path) -> Config:
    project_root = Path(__file__).resolve().parents[2]
    config = Config(str(project_root / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", _database_url(database_path).replace("%", "%%"))
    return config


def _current_revision(database_path: Path) -> str | None:
    return inspect_existing_database(database_path).current_revision


def prepare_database(*, database_path: Path | None = None) -> Path:
    """Migrate a new LocalAppData database; only verify an existing one.

    Existing databases are never auto-upgraded. Shop data must first be backed up
    and upgraded through a deliberate maintenance procedure.
    """
    path = (database_path or settings.database_path).resolve()
    config = _alembic_config(path)
    script = ScriptDirectory.from_config(config)
    heads = script.get_heads()
    if len(heads) != 1:
        raise DatabaseMigrationStateError("the application migration graph has multiple heads")

    if path.exists():
        inspection = inspect_existing_database(path)
        current = inspection.current_revision
        if current != heads[0]:
            raise DatabaseMigrationStateError(inspection, heads[0])
        return path

    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        # Claim a genuinely new path atomically. If another process created it
        # after the check above, treat it as existing and never migrate it.
        with path.open("xb"):
            pass
    except FileExistsError:
        inspection = inspect_existing_database(path)
        if inspection.current_revision == heads[0]:
            return path
        raise DatabaseMigrationStateError(inspection, heads[0]) from None

    command.upgrade(config, "head")
    current = _current_revision(path)
    if current != heads[0]:
        inspection = inspect_existing_database(path)
        raise DatabaseMigrationStateError(inspection, heads[0])
    return path
