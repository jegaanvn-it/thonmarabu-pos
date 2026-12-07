from __future__ import annotations

import os
from pathlib import Path
from uuid import uuid4

from app.core.config import settings


def database_selection_file() -> Path:
    """Return the small local preference that remembers an explicit DB choice."""
    return settings.config_dir / "selected_database_path.txt"


def _legacy_database_selection_file() -> Path:
    return settings.data_dir.parent / "selected_database_path.txt"


def get_database_path(
    *,
    default_path: Path | None = None,
    selection_file: Path | None = None,
) -> Path:
    """Resolve an explicit environment override, remembered choice, or normal default."""
    environment_path = os.environ.get("THONMARABU_DATABASE_PATH")
    if environment_path:
        return Path(environment_path).expanduser().resolve()

    remembered_files = (
        (selection_file,)
        if selection_file is not None
        else (database_selection_file(), _legacy_database_selection_file())
    )
    for remembered_file in remembered_files:
        if remembered_file.exists():
            selected = remembered_file.read_text(encoding="utf-8").strip()
            if not selected:
                raise ValueError(f"database selection file is empty: {remembered_file}")
            return Path(selected).expanduser().resolve()

    return (default_path or settings.database_path).expanduser().resolve()


def remember_database_path(path: Path, *, selection_file: Path | None = None) -> Path:
    """Persist an explicitly selected database path using an atomic file replace."""
    destination = selection_file or database_selection_file()
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name(f"{destination.name}.{uuid4().hex}.tmp")
    try:
        with temporary.open("x", encoding="utf-8", newline="\n") as stream:
            stream.write(f"{path.expanduser().resolve()}\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, destination)
    finally:
        temporary.unlink(missing_ok=True)
    return destination
