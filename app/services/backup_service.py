from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app import __version__, models
from app.core.config import settings
from app.database.backup import (
    BackupVerificationResult,
    RestoreResult,
    backup_database,
    restore_database,
    verify_backup,
)
from app.database.selection import get_database_path, remember_database_path
from app.database.startup import inspect_existing_database
from app.services import audit_query_service, audit_service
from app.services.permissions import (
    MANAGE_SETTINGS,
    RESTORE_BACKUP,
    RUN_BACKUP,
    AuthorizationError,
    has_permission,
)


@dataclass(frozen=True, slots=True)
class DatabaseInfo:
    app_version: str
    database_path: Path
    database_size_bytes: int
    alembic_revision: str | None
    integrity: str | None
    journal_mode: str | None
    app_data_dir: Path
    backup_dir: Path
    config_dir: Path
    log_dir: Path
    integrity_status: audit_query_service.IntegrityStatus


def _require_actor_permission(session: Session, actor: models.User, permission_code: str) -> models.User:
    current = session.scalar(
        select(models.User)
        .options(joinedload(models.User.role).joinedload(models.Role.permissions))
        .where(models.User.id == actor.id)
    )
    if current is None or not has_permission(current, permission_code):
        raise AuthorizationError(f"permission required: {permission_code}")
    return current


def create_encrypted_backup(
    session: Session | None = None,
    *,
    encryption_key: str,
    actor: models.User | None = None,
) -> Path:
    current_actor = (
        _require_actor_permission(session, actor, RUN_BACKUP)
        if session is not None and actor is not None
        else None
    )
    path = backup_database(
        database_path=get_database_path(),
        destination_directory=settings.backup_dir,
        encryption_key=encryption_key,
    )
    if session is not None and current_actor is not None:
        audit_service.log(
            session,
            user_id=current_actor.id,
            action="backup_created",
            entity="backups",
            entity_id=path.name,
            new_value={"filename": path.name, "size_bytes": path.stat().st_size},
            reason="Owner created verified encrypted backup",
        )
        session.commit()
    return path


def verify_encrypted_backup(
    session: Session | None = None,
    *,
    backup_path: Path,
    encryption_key: str,
    actor: models.User | None = None,
) -> BackupVerificationResult:
    current_actor = (
        _require_actor_permission(session, actor, RUN_BACKUP)
        if session is not None and actor is not None
        else None
    )
    result = verify_backup(backup_path=backup_path, encryption_key=encryption_key)
    if session is not None and current_actor is not None:
        audit_service.log(
            session,
            user_id=current_actor.id,
            action="backup_verified",
            entity="backups",
            entity_id=result.backup_path.name,
            new_value={
                "revision": result.revision,
                "financial_entries": result.financial_entries,
                "audit_entries": result.audit_entries,
            },
            reason="Verified encrypted backup integrity",
        )
        session.commit()
    return result


def list_encrypted_backups(*, directory: Path | None = None, limit: int = 25) -> list[Path]:
    """List recent encrypted backup files from the selected backup folder."""
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
        raise ValueError("backup history limit must be a positive integer")
    backup_directory = (directory or settings.backup_dir).expanduser()
    if not backup_directory.is_dir():
        return []
    backups: Sequence[Path] = tuple(
        sorted(
            (path for path in backup_directory.glob("*.tmbak") if path.is_file()),
            key=lambda path: path.stat().st_mtime,
            reverse=True,
        )
    )
    return list(backups[:limit])


def restore_to_new_database(
    session: Session | None = None,
    *,
    backup_path: Path,
    destination_path: Path,
    encryption_key: str,
    actor: models.User | None = None,
) -> RestoreResult:
    current_actor = (
        _require_actor_permission(session, actor, RESTORE_BACKUP)
        if session is not None and actor is not None
        else None
    )
    result = restore_database(
        backup_path=backup_path,
        destination_path=destination_path,
        active_database_path=get_database_path(),
        backup_directory=settings.backup_dir,
        encryption_key=encryption_key,
    )
    remember_database_path(result.database_path)
    if session is not None and current_actor is not None:
        audit_service.log(
            session,
            user_id=current_actor.id,
            action="backup_restored",
            entity="backups",
            entity_id=backup_path.name,
            new_value={
                "restored_path": str(result.database_path),
                "safety_backup": str(result.safety_backup_path) if result.safety_backup_path else None,
            },
            reason="Restored verified encrypted backup to new database",
        )
        session.commit()
    return result


def get_database_info(session: Session, *, actor: models.User) -> DatabaseInfo:
    """Return active database metadata, storage paths, and chain integrity status."""
    current = _require_actor_permission(session, actor, MANAGE_SETTINGS)
    db_path = get_database_path()
    size_bytes = db_path.stat().st_size if db_path.is_file() else 0
    inspection = inspect_existing_database(db_path) if db_path.is_file() else None
    integrity_status = audit_query_service.get_integrity_status(session, actor=current)
    return DatabaseInfo(
        app_version=__version__,
        database_path=db_path,
        database_size_bytes=size_bytes,
        alembic_revision=inspection.current_revision if inspection is not None else None,
        integrity=inspection.integrity if inspection is not None else None,
        journal_mode=inspection.journal_mode if inspection is not None else None,
        app_data_dir=settings.app_data_dir,
        backup_dir=settings.backup_dir,
        config_dir=settings.config_dir,
        log_dir=settings.log_dir,
        integrity_status=integrity_status,
    )
