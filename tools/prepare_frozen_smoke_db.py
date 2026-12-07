from __future__ import annotations

import os
from pathlib import Path

from app.database.startup import prepare_database

database_path = os.environ.get("THONMARABU_DATABASE_PATH")
if not database_path:
    raise SystemExit("THONMARABU_DATABASE_PATH must point to the disposable smoke-test database.")
prepare_database(database_path=Path(database_path))
