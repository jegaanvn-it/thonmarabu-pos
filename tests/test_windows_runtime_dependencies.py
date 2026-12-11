from __future__ import annotations

import ast
import os
import subprocess
import sys
import zipfile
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


def test_pyinstaller_spec_includes_dynamic_migration_stdlib_imports() -> None:
    project_root = Path(__file__).resolve().parents[1]
    spec_text = (project_root / "packaging" / "thonmarabu_pos.spec").read_text(encoding="utf-8")
    spec_ast = ast.parse(spec_text)
    hidden_imports: list[str] = []
    for node in ast.walk(spec_ast):
        if isinstance(node, ast.keyword) and node.arg == "hiddenimports":
            hidden_imports = ast.literal_eval(node.value)
            break
    assert "logging.config" in hidden_imports

    env_tree = ast.parse((project_root / "migrations" / "env.py").read_text(encoding="utf-8"))
    env_modules = {
        node.module
        for node in ast.walk(env_tree)
        if isinstance(node, ast.ImportFrom) and node.module
    }
    assert "logging.config" in env_modules

    frozen_exe = project_root / "dist" / "ThonmarabuPOS" / "ThonmarabuPOS.exe"
    base_library = project_root / "dist" / "ThonmarabuPOS" / "_internal" / "base_library.zip"
    if frozen_exe.is_file() and base_library.is_file():
        frozen_modules: set[str] = set()
        with zipfile.ZipFile(base_library) as archive:
            for name in archive.namelist():
                frozen_modules.add(
                    name.replace("/", ".").removesuffix(".pyc").removesuffix(".__init__")
                )
        try:
            from PyInstaller.archive.readers import CArchiveReader

            carchive = CArchiveReader(str(frozen_exe))
            pyz = carchive.open_embedded_archive("PYZ.pyz")
            frozen_modules.update(pyz.toc.keys())
        except ImportError:
            pass
        if frozen_modules:
            assert "logging.config" in frozen_modules
