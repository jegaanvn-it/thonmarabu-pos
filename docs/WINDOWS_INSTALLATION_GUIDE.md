# Windows installation and first run

## Requirements

- 64-bit Windows 10 version 1809 or later, or Windows 11 (the supported Qt 6.12
  Windows configurations).
- A Windows account that can install software under Program Files and write to its
  own `%LOCALAPPDATA%` folder.
- Physical printer hardware or a printer driver is not required. This release generates
  and previews receipts on screen; physical printing is deferred.

Windows 10 general support ended on 14 October 2025. Verify the exact edition's
security-update coverage before deployment. Qt 6.12 is the final Qt release that
supports Windows 10. See Microsoft's
[Windows 10 lifecycle](https://learn.microsoft.com/en-us/windows/release-health/release-information)
and Qt's [Windows support table](https://doc.qt.io/qt-6.12/windows.html).

The application is packaged as a one-directory desktop application and does not need
Python, VS Code, Git or a terminal after installation. The installer creates Start Menu
and optional desktop shortcuts. It installs program files under Program Files. Business
data is stored separately under `%LOCALAPPDATA%\ThonmarabuPOS\` and is preserved by
uninstall and upgrade.

## First launch

1. Double-click **THONMARABU POS**.
2. Choose **Start with a fresh database** for a new shop installation, or choose
   **Restore encrypted backup** and provide the backup key.
3. Fresh setup creates an empty database and opens Owner account setup. There are no
   default credentials; create the first Owner account and save the displayed recovery
   key outside this computer.
4. Create a second active Owner account for continuity.

The default database lives at
`%LOCALAPPDATA%\ThonmarabuPOS\data\thonmarabu.db`. Backups, logs and local configuration
are stored separately under `backups`, `logs` and `config`.

## Database safety

The application migrates only a genuinely new database file. An existing unversioned or
unsupported database is never auto-migrated or overwritten. Startup explains the
condition and offers a separate development database or encrypted restore into a new
file. Existing shop data remains untouched. Restored backups must match this build's
Alembic head; unsupported revisions are rejected rather than silently upgraded.

## Upgrades and removal

Install the newer setup over the existing application directory. The installer does not
remove `%LOCALAPPDATA%\ThonmarabuPOS\` during upgrade or uninstall. Create and verify an
encrypted backup before upgrading a live installation, then test the new version against
a disposable copy first. Do not point a development build at the shop database.

For locked Windows build and installer instructions, see
[`WINDOWS_BUILD.md`](WINDOWS_BUILD.md). For printer configuration, see
[`PRINTER_SETUP_GUIDE.md`](PRINTER_SETUP_GUIDE.md); it documents the current deferral and
does not ask you to install a driver. The target device's checks are in
[`THINKPAD_DEPLOYMENT_CHECKLIST.md`](THINKPAD_DEPLOYMENT_CHECKLIST.md).

This folder contains installed program files only. The database, settings and backups
stay under `%LOCALAPPDATA%\ThonmarabuPOS\`; the installer is configured not to remove
that data on uninstall or upgrade. Keep a verified encrypted backup before upgrades.
The current installer has not passed an authorized installation test because Windows
Application Control blocked its unsigned loader. Do not weaken that policy; ask the
security administrator to approve the required signer/installer/loader first.
