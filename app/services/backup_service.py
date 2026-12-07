from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from app.core.config import settings
from app.database.backup import RestoreResult, backup_database, restore_database
from app.database.selection import get_database_path, remember_database_path


def create_encrypted_backup(*, encryption_key: str) -> Path:
    return backup_database(
        database_path=get_database_path(),
        destination_directory=settings.backup_dir,
        encryption_key=encryption_key,
    )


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
    *,
    backup_path: Path,
    destination_path: Path,
    encryption_key: str,
) -> RestoreResult:
    result = restore_database(
        backup_path=backup_path,
        destination_path=destination_path,
        active_database_path=get_database_path(),
        backup_directory=settings.backup_dir,
        encryption_key=encryption_key,
    )
    remember_database_path(result.database_path)
    return result
