from pathlib import Path

ROOT = Path(SPECPATH).resolve().parent
DATA_FILES = [
    (str(ROOT / "alembic.ini"), "."),
    (str(ROOT / "assets" / "thonmarabu_pos.ico"), "assets"),
]
for source in (ROOT / "migrations").rglob("*"):
    if source.is_file() and source.suffix in {".py", ".mako"} and "__pycache__" not in source.parts:
        relative_parent = Path("migrations") / source.relative_to(ROOT / "migrations").parent
        DATA_FILES.append((str(source), str(relative_parent)))

analysis = Analysis(
    [str(ROOT / "app" / "main.py")],
    pathex=[str(ROOT)],
    binaries=[],
    datas=DATA_FILES,
    hiddenimports=[
        "PySide6.QtSvg",
        # migrations/env.py is bundled as data and loaded dynamically by Alembic.
        "logging.config",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "pytest",
        "pytest_cov",
        "ruff",
        "tests",
        "PIL",
        "reportlab",
        "app.printing.windows_printer",
        "PySide6.QtPrintSupport",
    ],
    noarchive=False,
    optimize=1,
)
python_archive = PYZ(analysis.pure)
application = EXE(
    python_archive,
    analysis.scripts,
    [],
    exclude_binaries=True,
    name="ThonmarabuPOS",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    icon=str(ROOT / "assets" / "thonmarabu_pos.ico"),
    version=str(ROOT / "packaging" / "version_info.txt"),
)
bundle = COLLECT(
    application,
    analysis.binaries,
    analysis.datas,
    strip=False,
    upx=False,
    name="ThonmarabuPOS",
)
