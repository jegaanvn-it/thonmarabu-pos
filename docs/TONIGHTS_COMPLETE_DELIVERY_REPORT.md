# THONMARABU POS — Consolidated Delivery Report

> **Historical Stage 7B snapshot; not the current delivery or test report.** See
> [the current Windows deployment report](WINDOWS_DEPLOYMENT_IMPLEMENTATION_REPORT.md)
> for the verified implementation and remaining release gates.

Verification date: 30 November 2026 (client time)

This report records the implemented Windows desktop draft POS and the checks run in the
workspace. It does not authorize or begin Stage 8. No migrations were run against a shop
database, and no application details were sent to external services.

## 1. Working workflows

The following paths are implemented and covered by the automated service, database,
startup, persistence or UI tests:

- First-run Owner account creation, one-time recovery-key confirmation, sign-in, forced
  first-login password change, logout and role-based navigation. There are no default
  credentials.
- Owner business-day opening; opening and closing shifts with cash values; own-shift
  closure; reasoned Owner/In-charge cross-user closure; retained day and shift history.
  Open shifts and any draft/held bills block day close. A shift with a draft/held bill
  cannot close. No force-discard route exists.
- Category and dish creation/editing, activation and availability, search/filter, and
  Owner-only audited catalog price changes.
- Counter/takeaway drafts, snapshotted dish code/name/price, add/remove/quantity changes,
  integer-paise subtotal and final total, role discount limits, reasoned higher-role PIN
  approval, hold/resume/discard, reasoned cross-cashier held-bill access and Owner-only
  explicit held-line repricing.
- Draft bill creation idempotency and bill-version concurrency checks. A repeated UUID
  with the same actor and request returns the existing result; changed request content is
  rejected. Bill mutations and required events/audits are transactional.
- Restart persistence for Owner, catalog, business day, shift and held bill snapshots.
- First-run migration for an absent database; existing unversioned/outdated databases
  are refused without automatic migration. SQLite online backup checks integrity and
  foreign keys.

Discount arithmetic is fixed discount or percentage discount against the snapshot
subtotal. A positive discount at zero subtotal is rejected. The final draft total is
`subtotal − authorized discount`; storage uses integer paise and service calculations use
`Decimal`, never binary floats.

## 2. Stage 7B.1 corrections now in source

- `billing_service.set_role_discount_limit()` is Owner-only, requires a caller-supplied
  non-empty reason and writes its audit record in the same transaction as the policy
  update. Cashier/In-charge denial and atomic audit behavior have direct tests.
- Fixed discounts remain stored as the entered paise amount. The service calculates the
  effective percentage using `Decimal(discount_paise) * 10000 / subtotal_paise` for role
  cap validation, without pre-rounding that ratio. Percentage amounts round half-up to
  paise. Approver user ID and approval timestamp are stored and checked again when the
  bill subtotal or policy changes.
- A successful new bill includes one `bill_created` event in its creation transaction.
  Initial-item event failure rolls back bill creation; an idempotent retry does not add a
  second creation event.
- `canonical-json-v1` provides deterministic compact UTF-8 JSON with sorted keys,
  `ensure_ascii=False`, normalized UTC datetimes, and rejection of floats and non-string
  keys. It is used for request fingerprints and the `hash_version` on bill events. The
  fixed test vector passes. Events store canonical payload JSON and a version identifier;
  they are append-only but are not a hash chain.
- Item addition, removal, quantity/subtotal change and applicable policy changes all
  revalidate discount and approval sufficiency. Stale approvals cannot authorize a
  discount that exceeds the current subtotal or the actor's effective limit.
- Migration `c52a8d14f7e6` adds close guards and permits an Owner-only held-bill line
  reprice through the service. Repricing requires a reason and atomically changes only
  the bill snapshot plus audit/event entries; catalog price and product price history are
  unchanged.

The existing `audit_logs` hash chain, append-only draft `bill_events`, and future
financial integrity chain are separate mechanisms. The financial chain has not been
implemented.

## 3. Desktop interface review

The PySide6 interface uses a charcoal, dark-wood, parchment, brass/copper and forest-green
palette; original line icons; Segoe UI and Georgia when available; clear touch-sized
actions; and a persistent `NOT A TAX INVOICE` label on draft billing. Pages reviewed:
Owner setup, staff sign-in, operations overview, POS, held bills, dish book, shifts, staff
and settings.

The UI smoke suite captured each main screen at 1366×768 and 1920×1080. It checks
contrast ratios for key text colors, control accessibility names, minimum button heights,
keyboard shortcuts, resizing and a single POS empty state after refresh. Text rendering
was visually inspected after loading the available Windows fonts. There are no food
photography assets or product image field in this repository, so dish tiles use an
original plate-line illustration fallback. Real menu data appears only after the Owner
sets up the catalog; no fake statistics or demo dishes are seeded.

Operating-system high-DPI scaling, physical touch hardware, and a full manual cashier
session on the intended shop PC were not verified. Visual captures are from isolated test
data, not a live shop database.

## 4. Not implemented or explicitly deferred

- Invoice finalization or numbering; payments; receipts/PDF/printing.
- GST or any tax calculations, rates, classifications, fields or configuration.
- Refunds, cancellations, inventory/stock, suppliers and multi-branch operation.
- Encrypted backups and the SRS clean-machine restore authorized by a backup key.
- Financial integrity chain, external audit checkpoints, and verification at startup/day
  close/before restore.
- Cancellation request close blockers, shift adjustments, advanced reconciliation,
  abandoned-shift detection, inactivity timers and force-discard close workflows.
- Windows executable/installer packaging.

Future invoice work must preserve the approved Asia/Kolkata financial-year rule and
`calculation_version = "v1_no_tax"`. Neither is invoice functionality in this build.
CA/legal review is required before any statutory/live billing workflow.

## 5. Launch, storage and backup

Run from PowerShell in the project directory:

```powershell
Set-ExecutionPolicy -Scope Process Bypass
.\run_pos.ps1
```

The normal Windows database path is:

```text
%LOCALAPPDATA%\ThonmarabuPOS\data\thonmarabu.db
```

In this Codex environment, `%LOCALAPPDATA%` resolves to a sandbox-specific path and the
corresponding database file is absent. This is not the shop PC's installation path; the
actual shop database location and revision remain unknown. The tests used disposable
temporary databases.

Create an integrity-checked backup with the POS closed:

```powershell
.\.venv\Scripts\python.exe -m app.database.backup
```

At the date of this historical Stage 7B snapshot, backups were not encrypted and
clean-machine restore was not implemented. The later Windows deployment work added
encrypted backup and restore to a new file. See the current
[backup and restore guide](BACKUP_AND_RESTORE_GUIDE.md) and
[deployment report](WINDOWS_DEPLOYMENT_IMPLEMENTATION_REPORT.md).

This historical report predates the Windows bundle; current executable and installer
status is recorded in the deployment report.

## 6. Migration and database verification

The source migration chain is linear:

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
  → c52a8d14f7e6 (head)
```

`f7a21c4d9e80` was not edited; `c52a8d14f7e6` is a new additive revision directly
after it. The fresh and populated Stage 7B migration tests upgraded schemas, checked
constraints/triggers and existing rows, and downgraded disposable databases. The full
suite also passed earlier-stage migration, startup refusal and database backup tests.
`alembic heads` reports `c52a8d14f7e6 (head)`. No migration was applied to the absent
configured database or to a shop installation.

## 7. Verification results

- Full pytest: **179 passed**, 1 warning, in **101.83s**. The warning is an AnyIO plugin
  deprecation notice for pytest's `CallSpec2` alias; it did not affect the run.
- Focused Stage 7B migration tests: **2 passed**. These cover fresh and populated
  upgrades plus disposable downgrade.
- Ruff lint: **All checks passed** (`ruff check .`).
- Optional `ruff format --check .`: reports 38 files that would be reformatted. A
  repository-wide formatting rewrite was not applied because it would touch broad,
  unrelated source and test files.
- `alembic heads`: **`c52a8d14f7e6 (head)`**.
- `run_pos.ps1`: PowerShell syntax parsed successfully; the app was not launched against
  the sandbox or a shop database.

The full test suite ran with system Python 3.12 and the project virtual-environment
packages added to the test process path, because this environment blocks direct loading of
some compiled modules from the virtual environment. Alembic subprocesses ran using a
temporary import-path helper that was removed after the run.

## 8. Changed areas

- `app/ui/`: themed PySide6 sign-in/setup, navigation, operations, POS, held bills,
  catalog, shift, staff and settings screens; accessible controls and original icons.
- `app/services/` and `app/repositories/`: billing settings, discount/audit atomicity,
  held-line repricing, close blockers, operational status and staff queries.
- `app/database/` and `migrations/`: safe first-run migration checks, integrity-checked
  backup, shared connection setup and additive revision `c52a8d14f7e6`.
- `tests/`: billing/discount/repricing/close rules, migration, startup, backup, full
  persistence flow and PySide6 screen checks.
- `run_pos.ps1`, `README.md`, `docs/decisions.md`, SRS addendum/checklist traceability,
  Stage 7 reports, and `docs/TRACKED_ISSUES.md`.

## 9. Readiness

The Stage 7B build in this historical report was suitable for continued local
development and draft-operation review. Passing tests do not establish production
readiness. It was **not legally ready for live statutory billing** and had no
invoice/payment flow. Current Windows packaging, encrypted backup, printer and remaining
release-gate status are in the deployment report linked above.
