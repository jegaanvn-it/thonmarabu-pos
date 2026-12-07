# Reproducible Windows build

Build on native 64-bit Windows. The frozen application uses Python 3.12, pinned
PySide6 6.12.0, a committed uv lockfile, and PyInstaller one-directory packaging.
Production dependencies, Qt plugins, application assets, alembic.ini, and the complete
migrations directory are included. Tests and development-only packages are excluded
from the frozen application.

## Prerequisites

- Native 64-bit Windows build host.
- Python 3.12 and uv available on PATH.
- Inno Setup 6 to compile the optional installer.
- Windows application-control policy must permit the built executable to run.

The pinned Qt 6.12 runtime supports Windows 10 1809+ x64 and Windows 11 x64; Qt 6.12 is
the last Qt release supporting Windows 10
([Qt for Windows](https://doc.qt.io/qt-6.12/windows.html)). Runtime compatibility does
not mean that an OS is still security-supported. For deployment policy, see
[`WINDOWS_COMPATIBILITY.md`](WINDOWS_COMPATIBILITY.md). Windows 10 general support ended
on 14 October 2025; only a current security-supported edition/enrollment is acceptable
for shop data.

## Build and verify

From the project directory in PowerShell:

```powershell
uv lock --check
uv sync --frozen --extra dev --group release
uv run --frozen --extra dev --group release python -m pytest -q
uv run --frozen --extra dev --group release ruff check .
.\packaging\build_windows.ps1
.\packaging\smoke_frozen.ps1
```

The onedir bundle is written to `dist\ThonmarabuPOS\`. The build script checks for
`ThonmarabuPOS.exe`, Qt's `platforms\qwindows.dll`, version metadata, the icon,
`alembic.ini`, bundled migration revisions, and the absence of `QtPrintSupport.pyd`,
`Qt6PrintSupport.dll`, and the Windows printer backend. Receipt generation and on-screen
preview use no physical printer. Physical printing is deferred; no printer driver,
ESC/POS library, queue discovery or Qt PrintSupport module is a startup dependency. The
smoke script
creates a disposable current-head database under
`build`, starts the frozen executable with Python removed from PATH, checks that the
process stays alive, then removes only that unique smoke profile.

To create the setup program after installing Inno Setup 6:

```powershell
.\packaging\build_installer.ps1
```

Or run both packaging steps:

```powershell
.\packaging\build_release.ps1
```

The expected installer path is `dist\installer\ThonmarabuPOS_Setup.exe`. The Inno
Setup source installs to Program Files, creates Start Menu and optional desktop
shortcuts, offers optional launch after install, and leaves `%LOCALAPPDATA%\ThonmarabuPOS`
untouched on uninstall and upgrade.

Builds are tied to `uv.lock` and the current Windows Qt/Python wheels. Build artifacts
are not signed. A shop deployment should use a trusted signing identity and be tested
under the target computer's application-control policy before installation.

Current UI captures/tests cover 1366×768, 1600×900 and 1920×1080 logical window sizes.
They are not physical display or 100/125/150/200% Windows DPI acceptance tests. See the
compatibility matrix for the verified boundary and target-device checklist.

## Data location

The database, encrypted backups, logs, and settings are stored below
`%LOCALAPPDATA%\ThonmarabuPOS\`, outside the install directory. Existing unversioned
databases are never auto-migrated. First-run setup asks whether to create a fresh
database or restore a supported encrypted backup. Restore only accepts the database
revision shipped with this build and writes to a new file.
