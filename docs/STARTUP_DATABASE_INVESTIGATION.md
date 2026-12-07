# Startup database investigation

## Finding

The configured profile database was inspected on 2026-12-01 at:

```text
C:\Users\rocki\AppData\Local\ThonmarabuPOS\data\thonmarabu.db
```

This is the Windows profile path corresponding to
`%LOCALAPPDATA%\ThonmarabuPOS\data\thonmarabu.db`. The Codex process environment
uses a sandbox-specific `LOCALAPPDATA`, which did not contain this file; the normal
Windows profile path above was inspected separately.

The file is an **empty, unversioned SQLite shell**, not a legacy shop database. Its
SQLite integrity check passed, its page count was 1, and it had no non-internal schema
objects, no `alembic_version` table or row, and no application data. Its SQLite
`application_id`, `user_version`, and `schema_version` were all zero; journal mode was
WAL. Its observed creation and modification time was 2026-11-29 16:10:40 UTC.

The immediate startup error is explained by the startup rule: the file exists, but it
has no Alembic revision. An existing unversioned database is not treated as a first-run
database. SQLite does not record which process created an empty file, so the exact
creator cannot be established from the available evidence. An earlier application or
other process opening the path is plausible, but is not proven. The file has no legacy
shop data to migrate based on this inspection.

## Verified backup

A backup was created before proposing any migration:

```text
C:\Users\rocki\Documents\ThonmarabuPOS-Backups\thonmarabu-empty-unversioned-20261201T154243Z-cad0f2fa.db
```

The backup is 4096 bytes, passed `PRAGMA integrity_check` (`ok`), had no foreign-key
violations, and preserved the empty schema state. The source file's SHA-256 before and
after the read-only inspection was identical:

```text
d405fbc2df562fce249630e4ce77beebfb8bfd930b23db6660d919028115b515
```

No migration, Alembic stamp, deletion, replacement, or schema write was performed on
the inspected database. No WAL or SHM sidecar was present during the filesystem check.

## Startup behavior

Startup now opens existing SQLite files in read-only/query-only mode for inspection.
It displays the database state and expected migration head. The Owner can exit or select
a separate, unused development database path. The application atomically claims that
new path before running Alembic; if another file appears first, startup inspects it and
does not migrate it. The chosen path is remembered outside the database. The
`THONMARABU_DATABASE_PATH` environment variable has precedence over that remembered
choice.

## Safest next action

Keep the verified original and backup untouched. If development needs to continue, launch
the app and select a new, unused development database path when prompted (or set
`THONMARABU_DATABASE_PATH` to a new filename). The app will initialize only that new
database. Do not select the existing profile file for migration. A separate real shop
database, if one exists, needs its own backup and read-only inspection before any
maintenance plan is considered.
