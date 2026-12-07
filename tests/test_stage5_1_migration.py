from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from sqlalchemy import create_engine, inspect, text

PROJECT_ROOT = Path(__file__).resolve().parents[1]
STAGE5_REVISION = "d5e1b4c7a230"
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


def test_stage5_1_recovery_lockout_migration_preserves_existing_key(tmp_path):
    local_app_data = tmp_path / "localappdata"
    _run_alembic(local_app_data, "upgrade", STAGE5_REVISION)
    database_path = (
        local_app_data / "ThonmarabuPOS" / "data" / "thonmarabu.db"
    )
    engine = create_engine(f"sqlite+pysqlite:///{database_path.as_posix()}")
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO recovery_keys "
                "(key_hash, created_at, confirmed_at) "
                "VALUES ('$argon2id$test', '2026-11-30 00:00:00', "
                "'2026-11-30 00:01:00')"
            )
        )
    engine.dispose()

    _run_alembic(local_app_data, "upgrade", "head")
    engine = create_engine(f"sqlite+pysqlite:///{database_path.as_posix()}")
    columns = {column["name"] for column in inspect(engine).get_columns("recovery_keys")}
    assert {"failed_attempts", "locked_until"}.issubset(columns)
    with engine.connect() as connection:
        row = connection.execute(
            text(
                "SELECT key_hash, failed_attempts, locked_until "
                "FROM recovery_keys WHERE id=1"
            )
        ).one()
    assert row == ("$argon2id$test", 0, None)
    engine.dispose()

    _run_alembic(local_app_data, "downgrade", STAGE5_REVISION)
    engine = create_engine(f"sqlite+pysqlite:///{database_path.as_posix()}")
    columns = {column["name"] for column in inspect(engine).get_columns("recovery_keys")}
    assert "failed_attempts" not in columns
    assert "locked_until" not in columns
    with engine.connect() as connection:
        assert connection.scalar(text("SELECT count(*) FROM recovery_keys")) == 1
    engine.dispose()
