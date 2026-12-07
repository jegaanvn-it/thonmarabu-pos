# Stage 7A.1 Implementation Report

**Historical note:** the eight-item SRS v1.2 checklist was supplied after this report was
written and is now preserved in `SRS_v1.2_requirements_checklist.md`. This report's
statement that the list was not supplied was accurate at that time, not current status.
Later 7B.1 changes to close blockers are recorded in the Stage 7B and consolidated
delivery reports.

**Status:** Passed. The Owner has subsequently approved Stage 7B's simplified first-draft
implementation scope.

## Changes

- Added migration `d4f8b12c6a90` after `a37d9c6e1b50`; earlier migrations were not edited.
- Enforced one row per `business_date` with a unique SQLite index. Before applying it,
  the migration checks for duplicate existing dates and stops before schema changes if it
  finds any. Duplicate-date migration failure was tested with populated data.
- Business-day service now validates a proposed date inside `BEGIN IMMEDIATE`: it must
  match the current IST date, be later than the latest closed date, and there must be no
  open day. The database still enforces at most one open day. No reopen operation exists.
- Added `opening_cash_paise`, `counted_cash_paise`, and `forced` to shifts. New opens and
  closes require explicit non-negative integer-paise amounts in the service. SQLite checks
  reject non-integer/negative cash values; triggers require opening cash for new shifts
  and counted cash for closure. Cross-user Owner/In-charge closure records the closer,
  mandatory reason, `forced=true`, and audit entry in one transaction.
- Existing cash history is not guessed: legacy cash columns remain `NULL`. Legacy closed
  shifts where the closer differs from the owner are marked `forced=true` based on the
  existing Stage 7A manager-close evidence.
- Confirmed `day.finalize` permits Owner and In-charge and rejects Cashier; open shifts
  continue to block closing the business day. Close audit and state changes roll back
  together.
- Made production Argon2id parameters explicit at their existing default values
  (time_cost 3, memory_cost 65536, parallelism 4). Fast test parameters remain isolated in
  `tests/conftest.py` and are verified not to replace the production factory.
- Updated the SRS addendum and recorded that the referenced eight-item SRS v1.2 checklist
  was not supplied. The verification table intentionally leaves those eight entries
  unverified rather than inventing their content.

## Migration verification

- Fresh upgrade from `b7a5c102d649` through head passed.
- Populated Stage 7A upgrade preserved an open day, open shift, and legacy manager-closed
  shift; unknown cash remained `NULL` and existing manager-close evidence became
  `forced=true`.
- Downgrade from `d4f8b12c6a90` to `a37d9c6e1b50` passed and preserved populated rows.
  Existing Stage 7A SQLite triggers were restored after the SQLite table rebuild,
  including the day-close trigger that references `shifts`.
- Full disposable downgrade to `b7a5c102d649` passed.
- A migration attempt with duplicate pre-existing dates failed before changing tables,
  columns, indexes, triggers, or rows.

## Verification results

- Focused Stage 7A/7A.1 and migration tests: **34 passed**.
- Full pytest suite: **142 passed in 75.54s**.
- Ruff: **All checks passed!**
- Alembic source graph head: **`d4f8b12c6a90`**.
- The configured sandbox database path resolved to
  `C:\Users\rocki\AppData\Local\Packages\openai.codex_2p2nqsd0c76g0\AC\#!sandbox.{6b0103eb-02a4-4426-855b-eb5dbe8e8ff5}\ThonmarabuPOS\data\thonmarabu.db`; the file does not exist. Its applied revision and any shop database revision remain unverified.

## Remaining issues and boundaries

- The referenced eight agreed SRS v1.2 scope items are not enumerated in the approval or
  current addendum. Their row-by-row requirements remain unverified pending the source
  list.
- Warn when a business day stays open over 24 hours (dashboard stage) remains deferred.
- This pass does not add invoice finalisation, payments, tax/GST, refunds, cancellations,
  UI, inventory, dashboards, or advanced shift workflows.
