# Stage 3 Authentication Database Foundation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox syntax for tracking.

**Goal:** Add SQLAlchemy 2.x Role, RolePermission, and User models and an Alembic migration for the Stage 3 authentication database foundation.

**Architecture:** Keep models in `app/models`, extend the existing declarative metadata, and let the existing Alembic environment discover them through `app.models`. Tests use isolated in-memory SQLite with foreign-key enforcement; migration verification uses a disposable LOCALAPPDATA directory.

**Tech Stack:** Python 3.12+, SQLAlchemy 2.x, SQLite, Alembic, pytest.

**Spec:** `../../THONMARABU_POS_SRS_v1.1_DRAFT.txt`, `docs/decisions.md`, and the Stage 3 task requirements.

## Global Constraints

- Keep SQLite as the Phase 1 database and retain the existing WAL connection setup.
- Store only Argon2id PHC hash strings for passwords and approval PINs.
- Do not seed a default Owner or implement login UI/authentication services.
- Users are not deleted; their role foreign key must prevent deleting an assigned role.
- GST behavior and unrelated financial features are out of scope.

## Review Focus

- Duplicate user codes or role names must be rejected by SQLite constraints.
- Missing role references and role deletion with assigned users must be rejected with foreign keys enabled.
- Password/PIN fields must parse as Argon2id PHC strings at the ORM boundary, reject plaintext in the database, and accept a nullable approval PIN hash.
- Login and approval-PIN counters must reject negative values; absent PINs must not carry PIN lockout state.
- User records must be disabled rather than deleted.
- Auth timestamps must round-trip as timezone-aware UTC values; naive lock timestamps must be rejected.
- Alembic autogeneration and upgrade must produce the same three tables, constraints, and indexes without inserting users or roles, and include the SQLite user-delete guard.

---

### Task 1: Specify model behavior with tests

**Files:**
- Create: `tests/test_auth_models.py`

**Interfaces:**
- Consumes: `app.database.base.Base`; public models exported from `app.models`.
- Produces: model registration, defaults, relationships, and constraint behavior verified on SQLite.

- [x] Write tests for model registration, defaults/relationships, unique constraints, Argon2id-only hashes, nonnegative counters, foreign keys, and role-permission uniqueness.
- [x] Run `python -m pytest tests/test_auth_models.py -q`; before implementation, the registration test must fail because the auth tables are absent.

### Task 2: Implement and export the ORM models

**Files:**
- Create: `app/models/role.py`
- Create: `app/models/role_permission.py`
- Create: `app/models/user.py`
- Create: `app/database/utc_datetime.py`
- Modify: `app/models/__init__.py`

- [x] Implement typed SQLAlchemy models, named constraints, useful indexes, relationships, UTC timestamp handling, Argon2id PHC validation, and the SQLite user-delete guard.
- [x] Run the focused auth model tests and make them pass.

### Task 3: Generate the Alembic migration

**Files:**
- Create: one revision under `migrations/versions/`

- [x] Run Alembic autogenerate against a disposable database path.
- [x] Inspect the revision for the three requested tables, indexes, and foreign keys; verify it contains no seed rows and blocks user deletion.

### Task 4: Verify the migration and full test suite

**Files:**
- No additional files expected.

- [x] Upgrade the disposable database to `head`.
- [x] Inspect the generated SQLite schema, constraints, indexes, user-delete trigger, and empty user/role tables.
- [x] Run the full `pytest` suite.

**Workspace note:** This provided project has no `.git` directory, so no worktree or commit can be created without changing the supplied repository setup. Work in the authorized project directory and report that limitation.
