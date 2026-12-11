# Tracked issues and release limits

## Release blockers requiring external verification

- **Windows Application Control:** The current unsigned application was blocked before
  launch by Code Integrity events 3033 and 3077 on 2 December 2026 at 17:00:45; a local
  Code Integrity policy requires Enterprise signing level or an
  administrator-approved rule. Earlier diagnostics also blocked the extracted Inno
  Setup loader. Installation, upgrade and uninstall have not been accepted. The organization’s
  security administrator must approve a compliant publisher/signing identity or
  application/installer/loader allow rule. A regular Authenticode signature may not
  satisfy Enterprise signing level. Do not disable, weaken or bypass the policy.
- **Target ThinkPad:** This machine was not available. Its Windows edition/build,
  Windows 10 22H2 ESU enrollment, processor/driver state, 1366×768 rendering, scaling,
  touch, restart persistence and performance are unverified. The build host is not a
  substitute. Do not bypass Windows 11 hardware requirements on an i5-4300U system.
- **Physical printing deferred:** The universal release brief explicitly postpones
  printer support. The application generates and previews receipts on screen; no printer
  is needed. Historical print data and isolated backend code remain. No printer driver,
  queue discovery, Qt PrintSupport or ESC/POS module is part of the app startup/runtime
  package. Physical printing is a future separately scoped feature, not a blocker for
  this release; no hardware compatibility claim is made.
- **Packaged workflows:** PyInstaller and Inno Setup builds compile. The rebuilt
  `ThonmarabuPOS.exe` passed a 15-second frozen launch check against a disposable
  current-head database with Python stripped from `PATH`. Because both executables are
  `NotSigned` and require admin privileges for `ThonmarabuPOS_Setup.exe`, clean install,
  desktop-shortcut verification, upgrade and uninstall preservation on an authorized
  machine have not been executed yet.
- **Display scaling:** `MainWindow` minimum size is `640×440` and `LoginWindow` minimum is
  `420×340` with scrollable navigation, forms and bill items. Automated UI captures cover
  `910×485`, `1092×582`, `1366×768`, `1600×900` and `1920×1080` logical window sizes.
  Physical DPI behavior at 100%, 125%, 150% and 200% on the target ThinkPad remains
  unverified until tested on-device.

## Operational and security limitations

- **Financial chain scope:** `canonical-json-v1` covers invoices and line/payment
  snapshots, refunds, approved cancellations, business-day closing snapshots and
  historical price changes. Verification runs at startup, before backup/restore and at
  day close. It detects content changes while the chain remains intact. It cannot detect
  an attacker replacing the entire SQLite database and its local backups. Independent,
  restricted external checkpoints are not implemented.
- **Backup encryption key:** Backups use AES-GCM with an Argon2id-derived key. The POS
  does not save the key; losing it makes that backup unrecoverable. Keep it separately
  and practice a restore to a new disposable file.
- **Installation recovery key:** The installation-level recovery key has no hidden
  reset route. If lost, use another active Owner account for administration. Always
  create a second Owner and keep the one-time key outside the POS computer.
- **Payment confirmation:** UPI and card transactions are recorded only after operator
  confirmation. There is no gateway integration or automatic settlement verification.
- **Manual refund payout:** Refunds are recorded against the current open shift and
  reduce its expected cash when paid in cash. The application does not control a bank,
  card terminal or external payment app.
- **Unversioned/outdated database:** Startup never auto-migrates an existing unversioned
  or older database. A supported migration/upgrade plan for a real shop database must be
  backed up and verified separately before rollout.

## Deferred product requirements

- **Shift adjustments:** No adjustment workflow or separate creator/approver controls;
  SRS v1.2 item 7 remains deferred. Complex reconciliation and abandoned-shift handling
  are also not implemented.
- **Day reopen:** Closed business dates are retained and cannot be reopened in this
  build. The Owner reopen flow has not been implemented.
- **Branch operation:** This is a single-installation POS. Branch IDs, catalog backfill,
  branch-scoped uniqueness and cross-branch reporting are deferred.
- **Stock and suppliers:** Inventory, stock counts, recipes, supplier management and
  purchasing are not implemented.
- **Tax/legal documents:** GST calculations/schema, statutory tax invoices, tax rates,
  HSN/SAC and GST reports are excluded. Receipts say `NOT A TAX INVOICE`. Obtain CA/legal
  review before statutory use.
- **Additional outputs:** Invoice PDF generation, cash drawer commands, online payment
  processing and multi-terminal/cloud synchronization are not implemented.

## Database implementation notes

- SQLite checks that credential hashes begin with `$argon2id$`; it does not validate a
  full PHC hash string. Application writes to `users` must go through the auth/user
  services; do not write credentials through SQLAlchemy Core or raw SQL.
- SQLAlchemy and Alembic apply the shared SQLite connection pragmas. Any raw `sqlite3`
  connection must call `app.database.sqlite_pragmas.configure_sqlite` before database
  operations.
- SQLite triggers enforce many append-only and workflow rules. A future database backend
  needs equivalent constraints and migrations.
- Alembic downgrade removes tables and data. Use downgrade only on disposable development
  databases; never use it to roll back a live shop database.
- Existing price-history records were backfilled into the Stage 8 financial chain by the
  additive migration. The recorded database head is `e6b18a9d72c4`.

See [the final release report](FINAL_RELEASE_ACCEPTANCE_REPORT.md),
[Windows deployment guide](WINDOWS_BUILD.md), and
[ThinkPad checklist](THINKPAD_DEPLOYMENT_CHECKLIST.md).
