from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path


def test_application_startup_does_not_load_physical_printing_modules() -> None:
    project_root = Path(__file__).resolve().parents[1]
    environment = os.environ.copy()
    environment["QT_QPA_PLATFORM"] = "offscreen"
    script = """
import sys
import app.main
assert "PySide6.QtPrintSupport" not in sys.modules
assert "app.printing.windows_printer" not in sys.modules
"""
    result = subprocess.run(
        [sys.executable, "-c", script],
        cwd=project_root,
        env=environment,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert result.returncode == 0, result.stderr

