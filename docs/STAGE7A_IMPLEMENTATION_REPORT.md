# Stage 7A Implementation Report

**Historical report:** later 7B.1 implementation and final verification add day-close
blockers for all draft/held bills and shift-close blockers for active bills. See the
current Stage 7B and consolidated delivery reports.

**Status:** Stage 7A foundation completed. Its approved Stage 7A.1 correction pass is
documented in [STAGE7A_1_IMPLEMENTATION_REPORT.md](STAGE7A_1_IMPLEMENTATION_REPORT.md).
The Owner subsequently approved Stage 7B after 7A.1 verification.

## Implemented scope

- Added business_days with a local business date, status, opener, opening timestamp,
  closer, closing timestamp, and creation timestamp.
- Owner-only open_business_day() derives the date from the explicit opening timestamp
  in India Standard Time (UTC+05:30). The active database row stays open across midnight;
  no automatic rollover or reopen operation was added.
- A partial unique index permits only one open business day globally.
- Added shifts linked to a business day and user, with status and opening/closing
  timestamps. A partial unique index permits only one open shift per user.
- Users with the existing shift.manage_own permission can open and close their own
  shifts while a business day is open. Owner and In-charge can close another user's
  shift through the new shift.close_other permission; a non-empty reason is required
  and the closer is recorded.
- Business-day close uses the existing day.finalize permission and is blocked while
  any shift remains open. The service gives a friendly error and a SQLite trigger also
  enforces the invariant.
- Opening and closing actions append audit-log entries in the same transaction as their
  business-day/shift change. BEGIN IMMEDIATE protects invariant-sensitive writes.
- SQLite rules block deletion of business-day and shift rows, changes to opening/ownership
  details, reopening closed rows, and changes after closure. A manager-close trigger
  requires a reason when the closer differs from the shift owner.
- Added repository methods for active business day lookup, shift lookup, one-open-shift
  lookup, open-shift count, and inserts.

No branch table or branch_id was added. Branch scope remains deferred under the
approved single-installation first-draft boundary. Abandoned-shift detection, inactivity
timers, force-close reconciliation, cash reconciliation, shift adjustments, bill/held
bill rules, invoice finalisation, payments, tax, UI, printing, and inventory were not
implemented.

## Changed files

- Models: app/models/business_day.py, app/models/shift.py, app/models/__init__.py
- Repositories: app/repositories/business_day_repository.py,
  app/repositories/shift_repository.py
- Services and permissions: app/services/business_day_service.py,
  app/services/shift_service.py, app/services/permissions.py
- Migration: migrations/versions/a37d9c6e1b50_stage_7a_business_day_and_shifts.py
- Tests: tests/test_stage7a_business_day_shift.py, tests/test_stage7a_migration.py
- Decisions and scope: docs/decisions.md, docs/TRACKED_ISSUES.md,
  docs/STAGE7_DATABASE_IMPACT_REVIEW.md

Previously applied migrations were not edited.

## Migration

Revision a37d9c6e1b50 follows b7a5c102d649. It creates the two tables, constraints,
indexes, history/close guards, and the new day.open and shift.close_other role
permissions. Downgrade removes these tables, triggers, and permission rows.

The migration tests ran upgrades and downgrades in isolated temporary databases:

- Fresh database upgrade/downgrade passed.
- Populated database upgrade/downgrade passed; existing users and catalog rows remained.
- Direct database checks verified one-open-day/one-open-shift enforcement, close blocking,
  history immutability, and permission seeding.

The configured development database file was absent in this sandbox. No user/shop
database was upgraded; the applied revision of a deployed database remains unverified.

## Verification results

- Full pytest: 128 passed in 127.88s.
- Ruff: All checks passed!
- Alembic heads: a37d9c6e1b50 (head).
- Alembic history confirms a37d9c6e1b50 follows b7a5c102d649.
- Stage 7A-specific tests: 20 passed, including fresh/populated migration checks and
  concurrent business-day opening.

## Remaining limitations before Stage 7B

- There is no business-day reopen operation. Closed business-day and shift rows are
  immutable; an operational recovery policy for an accidentally closed day needs an
  explicit Owner decision before such a feature is added.
- The database enforces at most one open business day, not one business-day row per local
  date. Reopening/duplicate-date policy remains unimplemented.
- Business-day date uses the workstation clock at the explicit Owner open action,
  converted to UTC+05:30. The service does not auto-roll the business date at midnight.
- Branch support is deferred; the current model is global for the single-installation
  first draft.
- The Stage 7B migration and service add the approved held-bill day-close blocker.
- Force-close, abandoned-shift detection, inactivity timers, advanced cash reconciliation,
  adjustment approvals, and day-close snapshots remain deferred.
