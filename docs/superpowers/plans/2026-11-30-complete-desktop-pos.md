# THONMARABU POS Desktop Delivery Implementation Plan

> **For agentic workers:** Use superpowers:executing-plans inline. Steps use checkbox syntax for tracking.

**Goal:** Complete the approved Stage 7B corrections and deliver a coherent local PySide6 POS app around the existing services, without invoice finalization, payments, tax, refunds, cancellations, inventory or external services.

**Architecture:** Preserve UI → services → repositories → models/database. Qt Widgets screens call existing services using a short-lived SQLAlchemy session and the in-memory AuthSession; UI code contains formatting and interaction only. Fresh databases are migrated at first launch; an existing database is never auto-upgraded.

**Tech Stack:** Python 3.12+, PySide6 6.12, SQLAlchemy 2.x, Alembic, SQLite WAL, Pydantic, Argon2id, pytest and Ruff.

**Spec:** Owner's pasted “Tonight's Complete Delivery”, SRS v1.2 requirements checklist, and docs/SRS_v1.2_phase1_scope_addendum.md.

**Execution record:** Implementation and final-verification tasks below are complete.
Tests were run against the completed changes rather than as separate red-phase runs; no
expected-failure run is claimed. Windows high-DPI hardware and a shop-PC installation
remain unverified, as recorded in the delivery report.

## Approaches

- **Native Qt Widgets:** selected because PySide6 is already a required dependency and avoids a second frontend/runtime.
- Qt Quick/QML: not selected because no QML foundation exists and it would introduce a second UI pattern.
- Embedded web UI: rejected by the Owner's explicit no-web-frontend requirement.

## Global Constraints

- Keep all financial values as integer paise; use Decimal only for intermediate calculations.
- Never store or log passwords, PINs or recovery keys.
- No UI direct database writes; all mutations use services.
- Do not change applied migrations; use a new additive revision only where existing triggers require it.
- Do not migrate a pre-existing database automatically.
- No external network, web assets, or project-data disclosure.
- Keep session idle timeout at its configured default of five minutes.
- Display NOT A TAX INVOICE for draft bills; do not implement invoice, payment, tax, GST, cancellation, refund or printing workflows.
- Keep visual effects restrained and avoid blocking billing interactions.

## Review Focus

- Existing database at a non-head revision: startup must refuse automatic migration and explain the safe manual process.
- Empty first-run database: migration and Owner bootstrap must be atomic and never seed default credentials.
- Required discount approval becomes insufficient after a subtotal/policy change: reject the mutation and keep the bill unchanged.
- Held-bill price update fails at event/audit insert: restore item price, total and bill version.
- Close races with a bill mutation: BEGIN IMMEDIATE serializes the blocker check and close against bill writes.
- 1366×768 layout: keep primary product, quantity, total, hold and resume controls visible and keyboard reachable.

---

### Task 1: Close approved billing and operational invariants

**Files:**
- Modify: app/services/billing_service.py, app/repositories/billing_repository.py, app/repositories/business_day_repository.py, app/repositories/shift_repository.py, app/services/business_day_service.py, app/services/shift_service.py
- Modify: migrations/versions (additive revision only if needed for held-line repricing)
- Test: tests/test_billing_services.py, tests/test_stage7a_business_day_shift.py, tests/test_stage7b_migration.py

- [ ] Write RED tests for mandatory Owner policy reason, non-Owner denial, policy/audit rollback, zero-subtotal discount rule, creation-event rollback/idempotent retry, approved discount revalidation, draft/held close blockers, and Owner held-bill repricing with bill-event/audit and unchanged catalog price history.
- [ ] Run those focused tests and confirm expected failures.
- [ ] Implement minimal service/repository changes under BEGIN IMMEDIATE. Use the append-only bill_events row to preserve old/new bill snapshot prices and reason; add a new SQLite trigger migration only if the existing snapshot trigger prevents the approved held-only update.
- [ ] Verify failure injection rolls back price, totals, version, event and audit together.
- [ ] Run billing/day/shift/migration focused tests.

### Task 2: First-run persistence, safe startup and backup

**Files:**
- Create: app/database/startup.py, app/database/backup.py, run_pos.ps1
- Modify: app/main.py, app/core/config.py, migrations/env.py if needed, README.md
- Test: tests/test_database_startup.py, tests/test_database_backup.py

- [ ] Add RED tests for fresh-database migration, current-head startup, rejection of an existing unversioned/old database without mutation, backup integrity, and restore-to-temporary-database test only.
- [ ] Run tests and confirm expected failures.
- [ ] Implement first-run migration at stable LocalAppData path; use existing pragmas. Do not overwrite or auto-migrate an existing DB. Add SQLite online backup using the shared raw-connection pragma setup.
- [ ] Provide a Windows PowerShell launch path and clear backup/restore instructions.
- [ ] Run startup, migration and backup tests.

### Task 3: Authenticated application shell and operational screens

**Files:**
- Create: app/ui/theme.py, app/ui/components.py, app/ui/dialogs.py, app/ui/login_window.py, app/ui/main_window.py, app/ui/pages.py
- Modify: app/main.py
- Test: tests/test_ui_smoke.py

- [ ] Write RED Qt offscreen tests for login/first-owner/forced password change flows, role-gated navigation, navigation keyboard access, minimum 1366×768 geometry, and accessible names for essential controls.
- [ ] Run tests and confirm expected failures.
- [ ] Build the Cinematic Heritage HUD with warm contrast, brass/copper emphasis, parchment content, restrained line ornaments, vector food card placeholders where photography is unavailable, and no copied game assets.
- [ ] Implement dashboard/day/shift, POS, catalog, held bills, Owner settings and user-management screens by calling services only.
- [ ] Implement higher-role password-authenticated session plus PIN approval flow; do not mint unverified approver sessions.
- [ ] Add explicit NOT A TAX INVOICE banner in draft bill/held bill contexts.
- [ ] Run UI tests offscreen and inspect rendered screenshots at 1366×768 and 1920×1080.

### Task 4: End-to-end persistence and delivery verification

**Files:**
- Create/modify: tests/test_application_flow.py, README.md, docs/TRACKED_ISSUES.md, implementation reports.

- [ ] Add RED tests for login → open business day → open shift → create/edit/hold/resume bill → close/reopen app → verify persisted bill and item snapshots, plus business-day close blockers.
- [ ] Run the test and confirm the expected failure before wiring the flow.
- [ ] Implement only wiring required to pass through service APIs.
- [ ] Run full pytest, Ruff, fresh/populated migration tests, disposable downgrade, startup/login/UI smoke, bill persistence, permission and close-blocker tests.
- [ ] Read the final docs and inspect every screen for visual consistency, contrast, scaling, keyboard reachability and touch target size.
- [ ] Record actual launch command, database path, backup procedure, package status, migration chain, verified features and unresolved limitations.

## Calls settled for this delivery

- Use Qt Widgets because this app has no existing UI and PySide6 is already required.
- Reject percent discounts when subtotal is zero; an empty draft has no discountable amount.
- Block day/shift close on active bills; do not add force-discard in this pass.
- On an existing DB, verify its revision and refuse migration unless already at head; first-run migration is allowed only when the file did not exist.
- Do not package a Windows executable unless an installed packager is already available and a produced artifact can be launched and verified.
