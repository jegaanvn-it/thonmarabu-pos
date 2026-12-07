# THONMARABU POS — final product and release acceptance

## Universal Windows release update — 7 December 2026

This update supersedes printer-related statements in the historical report below.
Physical printing is deferred for the universal Windows release. Receipt generation and
on-screen preview remain; the current UI has no printer selection or print action. The
fresh application import and PyInstaller checks verify that Qt PrintSupport and the
Windows printer backend are excluded. Existing printer code/settings/history were
retained.

The full pytest suite passed **213 tests**; Ruff and `uv lock --check` passed. A fresh
onedir bundle was built and reported the Qt Windows platform plugin present and Qt
PrintSupport absent. The installer was not rebuilt in this delivery, fresh artifact
hashes were not recorded, and the rebuilt app was not launched. Windows Application
Control still blocks an authorized runtime/install acceptance test. Physical display
scaling at 100/125/150/200% and the ThinkPad are unverified; the main window currently
requires 1180×700 logical pixels. The package is not accepted for deployment.

The remaining sections record the earlier Stage 8 and printer-integration checkpoint;
their old package hashes do not identify the freshly built application.

**Verification date:** 2 December 2026  
**Source migration head:** `e6b18a9d72c4`  
**Release status:** **NOT ACCEPTED FOR SHOP DEPLOYMENT**. Source tests and package builds
pass, but current Windows Application Control blocks the unsigned application executable.
The installer has not passed an authorized install/upgrade/uninstall test, and the target
ThinkPad and physical printer were not available.

## Acceptance classification

| Area | Status | Evidence and limit |
|---|---|---|
| Authentication, roles, password change, lockout, recovery | IMPLEMENTED AND AUTOMATED-TESTED | Service, database and workflow tests; no default credentials. |
| Categories, dishes, availability and audited price history | IMPLEMENTED AND AUTOMATED-TESTED | Catalog tests and database constraints. |
| Business days, cashier shifts and cash close | IMPLEMENTED AND AUTOMATED-TESTED | Shift cash, reasoned cross-user close, active-bill/day blockers and retained history. Shift adjustments and day reopening remain out of scope. |
| Draft billing, snapshots, discounts, holds, concurrency and idempotency | IMPLEMENTED AND AUTOMATED-TESTED | Bill service, event, discount, repricing and migration tests. |
| Sale finalization, receipts, payments and numbering | IMPLEMENTED AND AUTOMATED-TESTED | Atomic invoice/payment tests, FY boundary, split tender/change and idempotency tests. UPI/card require manual confirmation. |
| Refund, void approval, reporting and CSV | IMPLEMENTED AND AUTOMATED-TESTED | Refund, cancellation/day-close, report and UI tests. Payment providers are not contacted. |
| Financial integrity chain | IMPLEMENTED AND AUTOMATED-TESTED | Content verification at startup, day close, backup and restore; it cannot detect replacement of the entire database and local chain. |
| Encrypted backup/restore | IMPLEMENTED AND AUTOMATED-TESTED | Authenticated encryption, database/foreign-key checks, chain verification, restore to a new file. Packaged GUI restore is not accepted. |
| User interface and printer workflow | IMPLEMENTED AND AUTOMATED-TESTED | PySide6 layout/accessibility smoke at 1366×768, English receipt layout, printer selection, preview and reprint audit. No physical output verified. |
| PyInstaller onedir bundle | PACKAGED-TESTED / RUNTIME BLOCKED | Build and bundle-content checks pass. The latest attempt migrated a disposable database to head, then Windows Application Control blocked the executable before the GUI started. No packaged workflow was accepted. |
| Inno Setup installer | PACKAGED-TESTED | Inno Setup 6.7.3 compiles the setup file. It is unsigned; installation, upgrade and uninstall are BLOCKED by policy and remain unverified. |
| Actual PeriPeri printer output | BLOCKED | No physical printer was available. Software tests are not hardware acceptance. |
| Target ThinkPad, Windows/ESU and display scaling | BLOCKED | Target device was not available. |
| GST, tax invoices, inventory, branches and shift adjustments | NOT IMPLEMENTED | GST/tax are explicitly excluded; other items remain deferred. |

No feature is classified **PHYSICALLY VERIFIED** in this environment.

## Implemented product workflows

- Argon2id authentication, role-permission checks in services, account controls, login
  lockout, in-memory idle sessions and installation-level recovery-key handling.
- Owner-maintained categories and dishes, generated immutable dish codes, availability,
  paise prices and append-only price history.
- Single open India-time business day; one open shift per user; counted cash, expected
  cash, reasoned discrepancy and authorized cross-user shift closure.
- Counter/takeaway bills with item snapshots, configurable quantity cap (default 99),
  authorized discounts, higher-role PIN approval, hold/resume/discard, Owner-only held
  repricing, append-only bill events, concurrency checks and idempotent creation.
- Atomic completed sales, immutable invoice/item/payment snapshots, partial/full refunds,
  approved voids, reports, CSV export, preview and audited receipt reprints.
- Encrypted backups, a Settings backup-history list, explicit first-run database choice,
  and restore only to a new path. Existing unversioned/older databases are never
  auto-migrated.

### Financial tables added by Stage 8

Migration `e6b18a9d72c4` adds `receipt_settings`, `invoice_counters`,
`daily_receipt_counters`, `invoices`, `invoice_items`, `payments`,
`invoice_print_attempts`, `refunds`, `cancellation_requests`, `financial_chain` and
`day_closing_snapshots`. It adds expected cash, cash difference and reason to `shifts`,
and `finalized_at` to `bills`. The unique invoice linked to a bill and the immutable
`finalized_at` marker identify a completed sale; the legacy constrained bill status
column remains for migration compatibility.

- Invoices store sale UUID, bill, reference, financial year and sequence, daily token,
  idempotency key/fingerprint, business day, shift, creator/finalizer, date, bill type,
  paise totals, `calculation_version = "v1_no_tax"`, receipt label/data and timestamp.
- Invoice items preserve product/category/name/code/quantity/price snapshots. Payments
  preserve cash/UPI/card method, applied amount, cash tender/change, reference, recorder,
  manual confirmer and timestamp.
- Refunds bind the original invoice, payout shift, amount, method, reason, idempotency key
  and actor. Cancellation requests preserve requester, decision, reason and payout shift.
- Day-close rows preserve an immutable closing snapshot. The financial chain stores
  entity type/id, canonical payload, `hash_version`, predecessor hash, row hash and time.
  SQLite constraints and triggers protect immutable financial rows and prevent incomplete
  invoice/payment chains.

### Financial rules and tax boundary

Sale finalization uses one `BEGIN IMMEDIATE` transaction. It validates current bill
version, line availability, totals, discount approval and exact payment sum; allocates an
Asia/Kolkata financial-year number and business-date token; writes invoice/item/payment
snapshots; marks the bill finalized; and appends financial-chain and audit entries.
Failure rolls everything back. Same-key/same-payload retry returns the existing invoice;
reusing the key with a different payload is rejected. Number counters roll back with a
failed transaction and numbers are not reused. A clock earlier than the last invoice
timestamp blocks finalization.

Cash, UPI and card amounts use integer paise; split payments are supported. Cash records
tendered amount and change. UPI/card are operator-confirmed and not verified by a gateway.
Refund payouts require an open shift on the active business date and reconcile against
that shift. Pending cancellation requests block day close. Reports filter by the invoice
timestamp in India time and separate gross, discounts, sales after discount and refunds.

The only calculation version is `v1_no_tax`. Product prices are final customer-facing
prices; total is subtotal minus authorized discount. There are no GST calculations,
rates, HSN/SAC, tax schema, tax reports or statutory tax invoices. Draft output says
`DRAFT — NOT A TAX INVOICE`; completed sales output says
`SALES RECEIPT — NOT A TAX INVOICE`. CA/legal review is still required before statutory
use.

The audit chain, draft `bill_events`, and financial integrity chain are separate. The
financial chain uses `canonical-json-v1` and SHA-256 over the prior hash plus canonical
payload. It covers invoice/item/payment content, refunds, approved cancellations, closing
snapshots and historical price records. Startup, day close, backup and restore verify it.
This is local tamper evidence; it cannot protect against replacement of the entire
database and its local backups. Independent restricted checkpoints are not implemented.

## Database lineage and tests

The migration is additive; no earlier revision was edited. Complete Alembic chain:

```text
7b4676f7a82e
  → a91d3f4c6e20
  → c84b1e6ad921
  → d5e1b4c7a230
  → e31c5b7a9d42
  → b7a5c102d649
  → a37d9c6e1b50
  → d4f8b12c6a90
  → f7a21c4d9e80
  → c52a8d14f7e6
  → 8ef0c1a9b2d3
  → e6b18a9d72c4 (head)
```

Fresh and populated migration upgrade/downgrade checks are part of the suite, including
preservation and financial-chain backfill of existing price history. Downgrade drops
Stage 8 data and is for disposable development databases only. No shop database was
opened, changed, stamped or migrated for this delivery.

Final source verification:

- Full pytest: **212 passed in 200.97 seconds**.
- Ruff: **All checks passed**.
- Focused PySide6 UI smoke after the last UI text correction: **2 passed**; Owner setup,
  sign-in and all eight application pages were reviewed from 1366×768 captures. The same
  smoke test generates 1920×1080 captures and checks resizing, contrast, accessible names,
  touch targets and keyboard navigation.
- `alembic heads`: **`e6b18a9d72c4 (head)`**.
- Migration tests cover fresh upgrade/downgrade and populated upgrade/backfill/downgrade.
- Frozen smoke attempt: the disposable profile database upgraded through
  `e6b18a9d72c4`; Windows blocked `ThonmarabuPOS.exe` at process start. The smoke did not
  reach the UI or any cashier workflow.

Representative tests include `test_finalization_is_atomic_idempotent_and_snapshots_split_payments`,
`test_financial_year_uses_finalization_timestamp_in_ist`,
`test_pending_cancellation_blocks_day_close_then_void_refunds_in_open_shift`,
`test_stage8_revision_is_linear_and_reversible_on_fresh_database`,
`test_stage8_upgrade_and_downgrade_preserve_prior_catalog_and_price_history`,
`test_backup_rejects_a_broken_financial_chain_and_removes_partial_file`, and
`test_main_window_has_role_navigation_touch_controls_and_resizes`.

## Windows package and Application Control

Build host: Windows 11 build `10.0.26300`, Python 3.12.9, PySide6/Qt 6.12.0,
PyInstaller 6.22.3 and Inno Setup 6.7.3. Qt 6.12 lists Windows 10 1809+ x64 and
Windows 11 as supported targets. The package contains the `qwindows.dll` platform plugin, Qt PrintSupport
module/library, icon, Alembic configuration and all 12 migrations.

Artifacts:

- Onedir application: `dist\ThonmarabuPOS\ThonmarabuPOS.exe`
- Installer: `dist\installer\ThonmarabuPOS_Setup.exe`
- Executable version: `0.1.0.0`
- App size/SHA-256: `9,079,261` bytes / `C55DF1B106313F13C625FD628A3A167D475CC26D2027DAD095263C1FB3081651`
- Installer size/SHA-256: `45,319,694` bytes / `56EAE1B81E53587FA867C495D117E8A633234A0575A7A7D7C3B713D10C8D32`
- Both executable and installer are **NotSigned**.

Read-only Code Integrity events on 2 December 2026 at **17:00:45** reported event IDs
**3077** and **3033** for the newly built `ThonmarabuPOS.exe`. Windows reports that it
did not meet Enterprise signing-level requirements or violated Code Integrity policy
  local Code Integrity policy. The process was blocked before the GUI started.
Earlier installer diagnostics recorded the same policy blocking the extracted Inno Setup
loader. The installer was compiled but was not launched for another install test.

**Required before deployment:** the organization’s Windows security administrator must
approve a signing identity meeting the policy’s Enterprise signing level for the app,
native `.dll`/`.pyd` dependencies, installer and extracted loader, or approve a suitable
publisher/hash allow rule. A normal Authenticode certificate may not be sufficient. No
policy was modified or bypassed. New installer install, upgrade, uninstall, data
preservation and packaged first-run/login/sales/backup workflows remain unverified until
that approval is in place and the tests are repeated on an authorized machine.

The installer source installs program files separately from `%LOCALAPPDATA%\ThonmarabuPOS`
and defines no uninstall deletion for user data. That is configuration/source evidence,
not a completed uninstall test.

## Files changed in this delivery

The project directory did not contain Git metadata, so a repository diff could not be
generated. The implementation and release work is concentrated in these files:

- Stage 8 schema: `migrations/versions/e6b18a9d72c4_stage8_sales_refunds.py`;
  financial, shift and bill models in `app/models/`; and sales, refund, integrity and
  reporting services in `app/services/`.
- Application workflows: `app/ui/main_window.py`, `app/ui/pages.py`,
  `app/ui/login_window.py`, `app/printing/receipt.py`,
  `app/printing/windows_printer.py`, `app/database/startup.py`, and
  `app/database/backup.py`.
- Automated coverage: `tests/test_sales_service.py`, `tests/test_stage8_migration.py`,
  `tests/test_database_backup.py`, `tests/test_receipt_printing.py`,
  `tests/test_ui_smoke.py`, and the authentication, catalog, shift and billing suites.
- Build and deployment: `pyproject.toml`, `packaging/build_windows.ps1`,
  `packaging/build_installer.ps1`, `packaging/build_release.ps1`,
  `packaging/smoke_frozen.ps1`, `packaging/thonmarabu_pos.spec`,
  `packaging/thonmarabu_pos.iss`, `packaging/version_info.txt`, and
  `assets/thonmarabu_pos.ico`.
- Operator and release documentation: `README.md`,
  `docs/SRS_v1.2_requirements_checklist.md`,
  `docs/SRS_v1.2_phase1_scope_addendum.md`, `docs/TRACKED_ISSUES.md`,
  `docs/decisions.md`, `docs/WINDOWS_BUILD.md`,
  `docs/WINDOWS_INSTALLATION_GUIDE.md`, `docs/PRINTER_SETUP_GUIDE.md`,
  `docs/BACKUP_AND_RESTORE_GUIDE.md`, `docs/THINKPAD_DEPLOYMENT_CHECKLIST.md`,
  `docs/USER_MANUAL.md`, and this report.

## Printer, ThinkPad and OS readiness

Receipt software supports installed Windows queues, 58/80 mm settings, 70 mm 80 mm
content layout, English text wrapping, preview, printer-error handling and audited
reprint confirmation. It sends raster output through Windows printing and no generic
ESC/POS cutter or cash-drawer commands. The printer driver controls auto-cut when
available. Automated tests do not prove real output. No PeriPeri printer was available;
USB driver, actual printable area, feed, darkness, cutter, paper-out sensor and printed
receipt remain **UNVERIFIED**.

The ThinkPad was not present. Its Windows version/edition, 22H2 ESU enrollment, RAM/SSD,
Intel graphics driver, 1366×768 screen, scaling, touch behavior, power/restart behavior
and performance have not been inspected. Layout tests at 1366×768 (and 1920×1080) are
not an on-device test.

Qt 6.12 supports 64-bit Windows 10 version 1809 or later and Windows 11; Qt identifies
6.12 as its last Windows 10-supporting release. [Qt's Windows support table](https://doc.qt.io/qt-6.12/windows.html)
lists the supported configurations. Microsoft’s commercial Windows 10 ESU instructions
apply to Windows 10 22H2 and list update/licensing prerequisites; the actual ThinkPad’s
edition and ESU enrollment must be verified by its administrator. [Microsoft ESU
requirements](https://learn.microsoft.com/en-us/windows/whats-new/enable-extended-security-updates).
The Intel Core i5-4300U is not in Microsoft’s current supported Intel processor list for
Windows 11; do not bypass Windows 11 requirements on this device. This is an inference
from [Microsoft’s supported processor list](https://learn.microsoft.com/en-us/windows-hardware/design/minimum/supported/windows-11-supported-intel-processors).

The app uses standard PySide6 widgets without GPU-heavy effects, but the older processor
and integrated graphics have not been benchmarked on the target device. A business
deployment should wait until the actual device, display, printer and signed package pass
the checklist in [THINKPAD_DEPLOYMENT_CHECKLIST.md](THINKPAD_DEPLOYMENT_CHECKLIST.md).

## Remaining work

- Obtain policy-admin approval and a compliant signed/allowed release; repeat clean
  install, launch, upgrade and uninstall tests without altering policy enforcement.
- On the authorized installation, verify first-run Owner setup, login, sale, hold/resume,
  persistence, backup and restore. Preserve `%LOCALAPPDATA%` data through upgrade and
  uninstall.
- On the actual ThinkPad, verify OS/ESU, 1366×768 scaling, touch targets, keyboard flow,
  responsiveness, restart persistence and backup/restore.
- After purchasing the printer, install its signed 64-bit Windows 10 driver, configure an
  80 mm roll and driver cutter, select the Windows queue in Settings, print a test, then
  verify draft and completed receipts, width, wrapping, feed, darkness, cutter and
  disconnect/paper-out behavior. Full steps are in
  [PRINTER_SETUP_GUIDE.md](PRINTER_SETUP_GUIDE.md).
- Complete SRS v1.2 shift-adjustment approval rules, Owner day-reopen flow, branch
  support, external financial checkpoints, inventory, PDF output and any statutory tax
  features only through a separately approved scope. GST remains excluded here.

## Reproducible Windows build

From the project directory in PowerShell, with the locked dependencies available and
Inno Setup 6 installed per user:

```powershell
uv lock --check
uv sync --frozen --extra dev --group release
uv run --frozen --extra dev --group release python -m pytest -q
uv run --frozen --extra dev --group release ruff check .
$env:UV_CACHE_DIR = Join-Path $PWD '.uv-cache\release-build'
$env:PATH = "$env:USERPROFILE\.local\bin;$env:USERPROFILE\AppData\Local\Programs\Inno Setup 6;$env:PATH"
.\packaging\build_release.ps1
.\packaging\smoke_frozen.ps1
```

The build writes the onedir bundle and setup file above. The smoke script uses a unique
disposable profile and removes it afterward. On this host its migration preparation
completed, but the executable was blocked by Application Control; rerun only after
security administration has approved the release under existing policy.

Run the installed application from **Start → THONMARABU POS** after an authorized,
signed installation. First-run setup asks whether to create a fresh database or restore
an encrypted backup. Operator instructions are in [USER_MANUAL.md](USER_MANUAL.md).
