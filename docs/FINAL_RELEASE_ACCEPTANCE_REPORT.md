# THONMARABU POS — final product and release acceptance

**Verification date:** 11 December 2026  
**Source migration head:** `e6b18a9d72c4`  
**Release status:** **CONDITIONALLY PACKAGED / NOT YET DEPLOYED ON SHOP DEVICE**. All 13 core
application modules are integrated, automated tests (`224 passed`) and linter checks pass,
and both the standalone PyInstaller bundle and Inno Setup installer were rebuilt and hashed
after updating login password policy to 4–6 numeric digits (`0-9`) on top of the frozen
`logging.config` packaging fix. The rebuilt standalone `ThonmarabuPOS.exe` passed a 20-second
frozen launch smoke check with Python removed from `PATH` against an isolated current-head
database, plus frozen-bundle fresh database migration to `e6b18a9d72c4` and LoginWindow
verification with a 4-digit Owner password. However, both binaries remain **NotSigned**;
authorized admin install/upgrade/uninstall checks and target ThinkPad on-device verification
have not been executed yet.

## Acceptance classification

| Area | Status | Evidence and limit |
|---|---|---|
| Dashboard (`Overview`) | IMPLEMENTED AND AUTOMATED-TESTED | Live business-day/shift status, daily IST sales, bill count, cash/UPI/card totals, discounts/refunds/voids, quick navigation and open drafts/held list. |
| Authentication & RBAC | IMPLEMENTED AND AUTOMATED-TESTED | Argon2id login for Owner, In-charge and Cashier (4–6 digit numeric login passwords `0-9`), forced first-login password change, lockout, Owner recovery-key reset, idle timeout and service-layer permission enforcement. |
| Menu Management (`Dish book`) | IMPLEMENTED AND AUTOMATED-TESTED | Categories, dishes, immutable sequential dish codes, availability toggles, Owner-only audited price changes, search and category/state filters. |
| Business Management (`Shifts`) | IMPLEMENTED AND AUTOMATED-TESTED | Single open India-time business day, cashier shifts, opening/expected/counted cash and variance tracking, reasoned cross-user close and close blockers. |
| Billing / POS (`Point of sale`, `Held bills`) | IMPLEMENTED AND AUTOMATED-TESTED | Counter/takeaway drafts, item search, `+`/`-`/remove, scrollable line list, role-limited discounts with higher-role PIN approval, hold/resume/discard and Owner held-line repricing. |
| Payments | IMPLEMENTED AND AUTOMATED-TESTED | Cash (with tendered/change), UPI and Card (manual operator confirmation), and exact multi-tender split payments in atomic transactions. |
| Sales History (`Sales history`) | IMPLEMENTED AND AUTOMATED-TESTED | Date-filtered and searchable completed bills with full transaction detail inspector (line items, payments, refunds, void status), receipt preview, refund and void request actions. |
| Refunds and Voids | IMPLEMENTED AND AUTOMATED-TESTED | Partial/full refunds against open shift, void requests and Manager/Owner approve/reject decisions with mandatory reasons, plus full void/refund history. |
| Reports (`Reports`) | IMPLEMENTED AND AUTOMATED-TESTED | IST sales report summary, Item & Category sales, Cashier & Shift performance, Refunds & Voids audit history, and CSV export. |
| Audit Logs (`Audit logs`) | IMPLEMENTED AND AUTOMATED-TESTED | Permission-scoped audit trail (`audit.view_all` / `audit.view_selected`), date/entity/text filtering, old/new JSON payload inspector, and live audit + financial chain verification. |
| Backup and Restore | IMPLEMENTED AND AUTOMATED-TESTED | AES-GCM + Argon2id encrypted backup creation, standalone `.tmbak` integrity verification, pre-restore safety backup, restore to new DB only, and Owner permission + audit logging. |
| Settings (`Settings`) | IMPLEMENTED AND AUTOMATED-TESTED | Role discount policies, max quantity per line, approval PIN, restaurant name/subtitle/address/contact, receipt width/font, backup/restore controls and active database/storage/chain info. |
| Receipt Preview | IMPLEMENTED AND AUTOMATED-TESTED | On-screen 58 mm / 80 mm English HTML preview for drafts and completed sales (`DRAFT — NOT A TAX INVOICE` / `SALES RECEIPT — NOT A TAX INVOICE`). |
| Responsive layout | IMPLEMENTED AND OFFSCREEN-TESTED | `MainWindow` minimum `640×440`, `LoginWindow` minimum `420×340`, scrollable nav rail/forms/bill items, tested offscreen at `910×485`, `1092×582`, `1366×768`, `1600×900` and `1920×1080`. Physical DPI on target ThinkPad unverified. |
| PyInstaller onedir bundle | PACKAGED AND FROZEN-RUNTIME VERIFIED | Built `ThonmarabuPOS.exe`, verified `qwindows.dll` + 12 migrations + `alembic.ini` + icon, excluded `QtPrintSupport` and `windows_printer`. Verified 6 frozen launch scenarios with Python removed from `PATH` against disposable profiles under `%LOCALAPPDATA%\ThonmarabuPOS`: empty first-launch prompt (`db_auto_created=False`), head-DB startup, populated-DB startup, restored-backup startup, unversioned-DB refusal (`SHA-256` unchanged), and tampered-chain refusal. Interactive human GUI walkthrough inside the frozen EXE requires the target desktop session. |
| Inno Setup installer | PACKAGED / INSTALL BLOCKED ON ELEVATION & SIGNING | Compiled `ThonmarabuPOS_Setup.exe` with Start Menu + default desktop shortcut and `%LOCALAPPDATA%\ThonmarabuPOS\` preservation. `NotSigned`; silent probe without admin elevation/signing exited with `SETUP_EXIT=1` before creating an Inno log. Authorized install, desktop-shortcut launch, upgrade and uninstall remain unverified. |
| Physical thermal printer | DEFERRED | Physical printing, USB driver, Qt PrintSupport and ESC/POS are intentionally excluded from this release; billing and startup never require a printer. |
| Target ThinkPad & Windows ESU | BLOCKED (HARDWARE UNAVAILABLE) | Target device was not present for on-device OS/ESU, scaling, touch and restart testing. |
| GST, tax invoices, inventory, branches, shift adjustments | NOT IMPLEMENTED | GST/tax excluded (`v1_no_tax`); other Phase 2 items remain out of scope. |

No feature is classified **PHYSICALLY VERIFIED** on the shop ThinkPad or a physical printer.

## Implemented product workflows and fixes

- Integrated all 13 requested modules into 10 navigation views in `MainWindow` (`Overview`,
  `Point of sale`, `Held bills`, `Dish book`, `Shifts`, `Sales history`, `Reports`, `Staff`,
  `Audit logs`, `Settings`), all backed by SQLAlchemy services and the single SQLite database
  under `%LOCALAPPDATA%\ThonmarabuPOS\data\thonmarabu.db`.
- Fixed a Stage 8 financial-chain bug in `app/services/product_service.py` where
  `change_product_price` serialized `effective_from` with `+00:00` while
  `financial_integrity_service.entity_payload` verified it without `+00:00` for
  migration-backfill compatibility. Both now use `_timestamp_text(history.effective_from)`.
- Fixed `parse_rupees` and payment/refund prefilled inputs (`rupees_input`) so prefilled
  or `₹`-prefixed rupee amounts parse cleanly during split payments and refunds.
- Added `app/services/audit_query_service.py`, `app/ui/audit_page.py`,
  `app/ui/sales_history_page.py`, `app/ui/receipt_preview.py`, staff password reset /
  unlock actions in `app/services/user_service.py`, and backup verification + database info
  services in `app/database/backup.py` and `app/services/backup_service.py`.
- Lowered window minimum dimensions (`MainWindow` `640×440`, `LoginWindow` `420×340`) and
  added screen-aware sizing, splitters and scroll areas so scaled laptop screens (e.g.
  1366×768 at 125%–150%) do not clip controls.
- **ASUS Windows 11 frozen migration fix (`logging.config`):**
  - *Observed failure:* Selecting **Choose separate development database** in the frozen
    build failed with `Database not opened — The selected file could not be prepared. No
    module named 'logging.config'`.
  - *Root cause:* `migrations/env.py` is bundled as data (`DATA_FILES`) in
    `packaging/thonmarabu_pos.spec` and loaded dynamically at runtime by Alembic. Its line-1
    `from logging.config import fileConfig` import was never imported statically by `app/`
    or `alembic`, so PyInstaller omitted `logging.config` from the frozen archive.
  - *Fix:* Added `"logging.config"` to `hiddenimports` in `packaging/thonmarabu_pos.spec`
    and added a regression assertion in `tests/test_windows_runtime_dependencies.py`.
    Scanned all imports across `migrations/` (`env.py` and all 12 revisions) and bundled
    packages (`alembic`, `mako`, `argon2`, `cryptography`); confirmed no other dynamic
    standard-library modules are missing from the frozen archive.

## Database lineage and verification results

Complete linear Alembic migration chain (12 revisions, additive):

```text
7b4676f7a82e → a91d3f4c6e20 → c84b1e6ad921 → d5e1b4c7a230 → e31c5b7a9d42 → b7a5c102d649
  → a37d9c6e1b50 → d4f8b12c6a90 → f7a21c4d9e80 → c52a8d14f7e6 → 8ef0c1a9b2d3 → e6b18a9d72c4 (head)
```

No shop database was opened, changed, stamped or migrated for this delivery.

Final verification commands and observed results:

- `uv lock --check`: **passed** (`Resolved 39 packages`).
- `ruff check .`: **All checks passed**.
- Full `pytest -q`: **224 passed in 151.02 seconds**, including `tests/test_auth_service.py`
  (covering 4–6 digit numeric password validation and legacy password sign-in),
  `tests/test_ui_smoke.py`, `tests/test_complete_pos_e2e.py`,
  `tests/test_application_flow.py`, `tests/test_windows_runtime_dependencies.py`
  (verifying `logging.config` in the spec and embedded `PYZ.pyz` archive inside
  `ThonmarabuPOS.exe`), and all migration, catalog, shift, billing, sales, refund, receipt
  and backup suites.
- `alembic heads`: **`e6b18a9d72c4 (head)`**.
- Frozen archive & executable verification on the rebuilt `6B8F8F45...` bundle (with Python
  removed from `PATH` for `ThonmarabuPOS.exe` launches and isolated disposable profiles; zero
  shop files touched):
  - **Frozen fresh DB migration & LoginWindow check:** Executed `prepare_database(...)`
    against a brand-new `thonmarabu-development.db` exclusively from `ThonmarabuPOS.exe`'s
    embedded `PYZ.pyz` + `_internal\base_library.zip`, verified `logging.config` loaded
    from the frozen archive, migrated all 12 revisions to `e6b18a9d72c4`, verified
    `LoginWindow` Owner setup with a 4-digit password (`4829`) -> recovery key confirmation
    -> navigation to Staff sign-in (`FROZEN_ARCHIVE_MIGRATION_AND_LOGIN_OK`), then launched
    `ThonmarabuPOS.exe` against that freshly migrated disposable DB with Python stripped from
    `PATH` (`FROZEN_20S_HEAD_DB_ALIVE=True` over 20 seconds).
  - **Unversioned DB safety:** Launched `ThonmarabuPOS.exe` against an unversioned SQLite file
    (`original_unversioned.db`); it refused auto-migration and left its SHA-256 hash untouched
    (`UNTOUCHED=True`).
  - **Earlier frozen checks on same app code (prior to spec `hiddenimports` addition):**
    Empty first-launch prompt (`db_auto_created=False`), populated-DB launch,
    restored-backup launch, and tampered financial-chain refusal.
- Installer probe: `ThonmarabuPOS_Setup.exe /SP- /VERYSILENT /SUPPRESSMSGBOXES /NORESTART`
  exited with `SETUP_EXIT=1` without creating an Inno log (`PrivilegesRequired=admin` +
  `NotSigned` under host Application Control/unprivileged session).
- Read-only Code Integrity / DeviceGuard query check in this session returned
  `UnauthorizedAccessException` / `CimException` due to standard-user / sandbox access
  boundaries; prior host Code Integrity records from 2 December 2026 documented Events
  `3033` and `3077` against unsigned POS/Inno Setup loader binaries.

## Windows package, hashes and external blockers

Build host: Windows 11 build `10.0.26300`, Python 3.12.9, PySide6/Qt 6.12.0,
PyInstaller 6.22.3 and Inno Setup 6.7.3. Bundle checks confirmed `qwindows.dll`,
`alembic.ini`, all 12 migration files, and `assets\thonmarabu_pos.ico` are bundled, and
`QtPrintSupport.pyd`, `Qt6PrintSupport.dll`, and `app.printing.windows_printer` are
excluded.

Artifacts:

- Onedir application: `dist\ThonmarabuPOS\ThonmarabuPOS.exe`
- Installer: `dist\installer\ThonmarabuPOS_Setup.exe`
- Executable version: `0.1.0.0` (`THONMARABU SUVIGAARA UNAVAGAM POS`)
- App size / SHA-256: `9,132,305` bytes / `6B8F8F4514ACA582DB78D0B2DF73653AD24A6865436BC30695A13AC86690665B`
- Installer size / SHA-256: `45,220,076` bytes / `C7D82AFB2B5BF3537406E8B229E8C303FD2CCE5D46B7CB53F9CC1BD1FBECD992`
- Authenticode signature status: **NotSigned** on both executables.

### External blockers before live shop deployment

1. **Signing / Windows Application Control approval:** Both executables are `NotSigned`.
   To satisfy Windows Defender Application Control (WDAC) / Enterprise Code Integrity
   policies without weakening security:
   - **Recommended (Code Signing):** Sign `ThonmarabuPOS.exe`, all bundled native `.dll` and
     `.pyd` files under `dist\ThonmarabuPOS\_internal\`, the Inno Setup uninstaller stub,
     and `ThonmarabuPOS_Setup.exe` (via Inno Setup `SignTool` so the extracted `is-*.tmp`
     setup loader is also signed) using a certificate trusted at the policy's required
     Enterprise signing level.
   - **Alternative (Administrator Allow Rule):** Approve a WDAC supplemental policy /
     publisher or hash allow rule covering `ThonmarabuPOS.exe`
     (`6B8F8F4514ACA582DB78D0B2DF73653AD24A6865436BC30695A13AC86690665B`), its bundled
     `.dll`/`.pyd` binaries, and an authorized deployment method for
     `ThonmarabuPOS_Setup.exe` (`C7D82AFB2B5BF3537406E8B229E8C303FD2CCE5D46B7CB53F9CC1BD1FBECD992`),
     noting that Inno Setup extracts a dynamically named `is-*.tmp` loader at runtime so a
     static hash on the setup `.exe` alone will not authorize the extracted loader.
   - Then perform clean install, desktop/Start Menu shortcut launch, upgrade, and uninstall
     (`%LOCALAPPDATA%\ThonmarabuPOS\` preservation) checks on an authorized machine.
2. **Target ThinkPad verification:** Verify the actual ThinkPad (Intel i5-4300U, 8 GB RAM,
   SSD, Intel integrated graphics, 1366×768 touchscreen, Windows 10 22H2 ESU / Windows 11
   status, physical 100%–200% DPI scaling, interactive GUI workflow walkthrough, and restart
   persistence) using [THINKPAD_DEPLOYMENT_CHECKLIST.md](THINKPAD_DEPLOYMENT_CHECKLIST.md)
   and [WINDOWS_INSTALLATION_GUIDE.md](WINDOWS_INSTALLATION_GUIDE.md).
3. **Physical printer (deferred):** Out of scope for this release; receipts are generated and
   previewed on screen.
