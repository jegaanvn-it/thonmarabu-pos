# THONMARABU SUVIGAARA UNAVAGAM POS

Offline-first Windows desktop restaurant POS built with Python 3.12+, PySide6,
SQLAlchemy, Alembic and SQLite. The current source includes user/role security, menu
management, business days and cashier shifts, draft and held bills, sale finalization,
payments, controlled refunds/void requests, sales reports, receipt generation and encrypted
backup/restore.

## Start the installed application

Use **THONMARABU POS** in the Windows Start menu or its desktop shortcut. The application
stores the live database, settings, logs and backups outside Program Files under:

```text
%LOCALAPPDATA%\ThonmarabuPOS\
```

On first run, choose **Start with a fresh database** or **Restore encrypted backup**.
Create the Owner account without default credentials, save the one-time recovery key
outside this computer, confirm it in setup, then create a second active Owner account.

For development from the project folder, run `.\run_pos.ps1` in PowerShell. Do not run
development or migration commands against a shop database.

## Database safety and upgrades

The default database is `%LOCALAPPDATA%\ThonmarabuPOS\data\thonmarabu.db`. The app
automatically prepares only a new, unused database. It reads an existing database to
check its Alembic revision and never auto-migrates an existing unversioned or older file.
If a database needs an explicit choice, startup explains the state and offers a separate
unused development database or restore to a new file. The source database remains
untouched. See [the investigation record](docs/STARTUP_DATABASE_INVESTIGATION.md).

## Current workflows

- Argon2id passwords and approval PINs, role permissions, login throttling, idle session
  expiry, Owner-managed staff and installation-level recovery key.
- Owner opens one India-time business day. Each staff member can have one open shift;
  shifts require cash counts on close. Differences and cross-user close require reasons.
  A day cannot close with open shifts, active draft/held bills or pending cancellation
  requests.
- Owner-managed categories and dishes, availability, search, immutable dish codes and
  audited price history.
- Counter/takeaway drafts with saved item/price snapshots, integer-paise calculations,
  role-limited discounts, approval PINs, hold/resume/discard, concurrency checks and
  idempotency.
- Sale finalization stores immutable invoice snapshots and split cash/UPI/card payments
  atomically. Invoice numbering uses the actual finalization timestamp in India time;
  daily receipt tokens reset with the business date. UPI/card entries require operator
  confirmation; no payment gateway verifies them.
- Owner/In-charge cancellation decisions and partial/full refunds are reasoned, recorded
  against an open shift, immutable, and included in reports and the financial integrity
  chain. Corrections never delete completed financial records.
- Sales, payment, item/category, discount, cashier/shift and day-close reports with CSV
  export. Receipts can be generated and previewed on screen. Physical printing is deferred
  and is not required to use this release. Draft output says `DRAFT — NOT A TAX INVOICE`;
  completed sale output says `SALES RECEIPT — NOT A TAX INVOICE`.
- AES-GCM encrypted backups, integrity/foreign-key checks, financial-chain verification,
  and restore to a new database only.

## Calculation and tax boundary

Prices are final customer-facing values. Subtotal is quantity × saved unit price;
final total is subtotal minus an authorized discount. Storage is integer paise and
intermediate calculations use `Decimal` where needed. `calculation_version` is
`v1_no_tax`. GST, tax rates, HSN/SAC, tax calculations and statutory tax invoices are
excluded. Do not represent sales receipts as GST-compliant documents; obtain CA/legal
review before statutory use.

## Release limitations

The onedir bundle and Inno Setup installer compile, but the unsigned installer loader is
blocked by this Windows host's Enterprise Application Control policy. A compliant
signature or administrator-approved allow rule is required before installation,
upgrade and uninstall can be verified. Do not weaken or bypass the policy. The target
ThinkPad was not available. Physical printing is intentionally deferred for this release;
receipt and print-history data/code are retained, but there is no printer selection or
physical print action in the current UI. See the [release acceptance report](docs/FINAL_RELEASE_ACCEPTANCE_REPORT.md),
[Windows compatibility matrix](docs/WINDOWS_COMPATIBILITY.md),
[ThinkPad checklist](docs/THINKPAD_DEPLOYMENT_CHECKLIST.md),
[printer status](docs/PRINTER_SETUP_GUIDE.md), and [tracked issues](docs/TRACKED_ISSUES.md).

## Development checks

```powershell
uv sync --frozen --extra dev --group release
uv run --frozen --extra dev --group release python -m pytest -q
uv run --frozen --extra dev --group release ruff check .
```

Architecture is `UI -> services -> repositories -> models/database`. Services do not
import PySide6. SQLite connections use foreign keys, WAL, `synchronous=FULL` and a busy
timeout. Raw `sqlite3` connections must use the shared pragma setup.
