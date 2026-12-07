# Encrypted backup and restore

The POS creates AES-GCM authenticated encrypted backups after a SQLite online backup.
An Argon2id-derived key encrypts each backup. The backup operation checks SQLite
integrity and foreign keys, requires the current Alembic schema, and verifies the
financial integrity chain before accepting the encrypted file. It decrypts the written
file in memory and repeats these checks. No plaintext backup file is written to disk.

## Create a backup

In **Settings**, choose **Create encrypted backup** and enter a strong key twice. Keep
the key in a password manager or another secure location away from the POS computer.
The key is not stored by the application and cannot be recovered if lost. Copy the
resulting `.tmbak` file to a separate protected device or storage location.

The backup reads the currently selected database, including committed WAL content. It
does not change the source journal mode and uses a unique file name rather than replacing
an earlier backup.

The command-line equivalent is:

```powershell
.\.venv\Scripts\python.exe -m app.database.backup backup
```

## Restore a backup

At first run, choose **Restore encrypted backup**. From an existing installation, choose
**Restore backup to a new file** in Settings. Select the `.tmbak` file, enter its key,
and choose a new, unused `.db` destination. The POS checks the key, authenticated
ciphertext, SQLite integrity, foreign keys and supported Alembic revision. If the
current active database exists, a verified encrypted safety backup is created first.

Restore never replaces an existing database or the active database. It selects the new
file for the next launch, so close and reopen the POS to sign in with the Owner account
stored inside the restored database. An unsupported or older schema is rejected and is
never auto-migrated.

Command-line restore also requires a new destination path:

```powershell
$destination = Join-Path $env:LOCALAPPDATA 'ThonmarabuPOS\data\restored.db'
.\.venv\Scripts\python.exe -m app.database.backup restore 'D:\Backups\backup.tmbak' $destination
$env:THONMARABU_DATABASE_PATH = $destination
```

The app's first-run chooser remembers a successful UI restore. The CLI prints its new
path; select it with `THONMARABU_DATABASE_PATH` or open it once through the POS database
selection flow.

## Recovery checks

- Verify a backup by restoring it to a separate disposable file before relying on it.
- A backup is refused if the source financial chain fails verification. At startup,
  before day close and before restore, a broken chain stops the related operation.
- Do not delete the source database after backup until the restored copy has been opened
  and checked by the Owner.
- Never copy a database over an open POS database.
- Keep at least one backup away from the POS machine, along with its encryption key in a
  separate secure channel.
- Backups are installation data and are not deleted by the installer or uninstaller.
- Backup restoration is limited to this build's current migration head. A future
  controlled upgrade procedure is required for older database revisions.
