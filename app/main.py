# UI startup converts migration/configuration errors into a user-facing message.
# ruff: noqa: BLE001

import logging
from pathlib import Path

from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QFileDialog, QInputDialog, QLineEdit, QMessageBox

from app.core.config import settings
from app.core.logging_config import configure_logging
from app.database.selection import get_database_path, remember_database_path
from app.database.session import create_session_factory
from app.database.startup import DatabaseMigrationStateError, prepare_database
from app.services import backup_service
from app.services.financial_integrity_service import verify_chain
from app.ui.login_window import LoginWindow
from app.ui.main_window import MainWindow
from app.ui.theme import apply_theme

logger = logging.getLogger(__name__)


def _suggested_development_path(default_path: Path) -> Path:
    candidate = default_path.with_name("thonmarabu-development.db")
    suffix = 2
    while candidate.exists():
        candidate = default_path.with_name(f"thonmarabu-development-{suffix}.db")
        suffix += 1
    return candidate


def _select_separate_database(
    default_path: Path, error: DatabaseMigrationStateError
) -> Path | None:
    choice = QMessageBox()
    choice.setIcon(QMessageBox.Icon.Warning)
    choice.setWindowTitle("Choose a database before starting")
    choice.setText("The configured database exists but is not versioned for this POS.")
    choice.setInformativeText(
        f"{error}\n\nThe existing file will be left untouched. To use this build, "
        "choose a different, unused file for a fresh development database. The POS "
        "will migrate only that new file and remember your selection."
    )
    choose_button = choice.addButton(
        "Choose separate development database", QMessageBox.ButtonRole.AcceptRole
    )
    restore_button = choice.addButton(
        "Restore encrypted backup to a new database", QMessageBox.ButtonRole.ActionRole
    )
    exit_button = choice.addButton("Exit", QMessageBox.ButtonRole.RejectRole)
    choice.setDefaultButton(exit_button)
    choice.exec()
    if choice.clickedButton() is restore_button:
        return _restore_startup_backup(default_path)
    if choice.clickedButton() is not choose_button:
        return None

    selected_name, _ = QFileDialog.getSaveFileName(
        None,
        "Choose a new POS database",
        str(_suggested_development_path(default_path)),
        "SQLite database (*.db)",
        options=QFileDialog.Option.DontConfirmOverwrite,
    )
    if not selected_name:
        return None

    selected_path = Path(selected_name).expanduser().resolve()
    if selected_path == default_path.resolve() or selected_path.exists():
        QMessageBox.warning(
            None,
            "Choose a new file",
            "Select a new, unused file path. Existing databases are never overwritten or migrated automatically.",
        )
        return None

    try:
        prepare_database(database_path=selected_path)
    except Exception as setup_error:
        QMessageBox.critical(
            None,
            "Database not opened",
            f"The selected file could not be prepared.\n\n{setup_error}",
        )
        return None

    try:
        remember_database_path(selected_path)
    except OSError as selection_error:
        QMessageBox.warning(
            None,
            "Database selection not remembered",
            f"The new database is ready for this session, but its path could not be saved. "
            f"Set THONMARABU_DATABASE_PATH to use it next time.\n\n{selection_error}",
        )
    QMessageBox.information(
        None,
        "Development database ready",
        f"A separate database is ready at:\n{selected_path}\n\n"
        "The original configured database remains unchanged.",
    )
    return selected_path


def _restore_startup_backup(default_path: Path) -> Path | None:
    backup_name, _ = QFileDialog.getOpenFileName(
        None,
        "Choose encrypted POS backup",
        str(settings.backup_dir),
        "Encrypted POS backups (*.tmbak)",
    )
    if not backup_name:
        return None
    suggested = default_path if not default_path.exists() else _suggested_development_path(default_path)
    destination_name, _ = QFileDialog.getSaveFileName(
        None,
        "Restore to a new database file",
        str(suggested),
        "SQLite database (*.db)",
    )
    if not destination_name:
        return None
    destination = Path(destination_name).expanduser().resolve()
    if destination.suffix.casefold() != ".db":
        destination = destination.with_suffix(".db")
    if destination.exists():
        QMessageBox.warning(
            None,
            "Choose a new file",
            "Restore will not overwrite an existing database. Choose an unused file name.",
        )
        return None
    encryption_key, accepted = QInputDialog.getText(
        None,
        "Unlock encrypted backup",
        "Backup encryption key:",
        QLineEdit.EchoMode.Password,
    )
    if not accepted:
        return None
    try:
        result = backup_service.restore_to_new_database(
            backup_path=Path(backup_name),
            destination_path=destination,
            encryption_key=encryption_key,
        )
    except Exception as error:
        QMessageBox.critical(
            None,
            "Backup was not restored",
            f"The selected database was not changed. Check the backup key and migration revision.\n\n{error}",
        )
        return None
    safety_note = (
        f"\nVerified safety backup: {result.safety_backup_path}"
        if result.safety_backup_path
        else ""
    )
    QMessageBox.information(
        None,
        "Restore verified",
        f"The restored database passed integrity, foreign-key and migration checks.\n\n"
        f"Path: {result.database_path}{safety_note}\n\nThe Owner account comes from the restored database.",
    )
    return result.database_path


def _first_run_database_choice(default_path: Path) -> Path | None:
    choice = QMessageBox()
    choice.setIcon(QMessageBox.Icon.Information)
    choice.setWindowTitle("Set up THONMARABU POS")
    choice.setText("Choose how to start this installation.")
    choice.setInformativeText(
        "Create a fresh local database for first-time Owner setup, or restore an encrypted backup. "
        "Restoring requires the backup encryption key and uses the Owner account inside that backup."
    )
    fresh_button = choice.addButton(
        "Start with a fresh database", QMessageBox.ButtonRole.AcceptRole
    )
    restore_button = choice.addButton(
        "Restore encrypted backup", QMessageBox.ButtonRole.ActionRole
    )
    exit_button = choice.addButton("Exit", QMessageBox.ButtonRole.RejectRole)
    choice.setDefaultButton(fresh_button)
    choice.exec()
    if choice.clickedButton() is restore_button:
        return _restore_startup_backup(default_path)
    if choice.clickedButton() is fresh_button:
        return default_path
    if choice.clickedButton() is exit_button:
        return None
    return None


def main() -> None:
    app = QApplication([])
    app.setApplicationName(settings.app_name)
    app.setQuitOnLastWindowClosed(True)
    apply_theme(app)
    configure_logging()
    icon_path = Path(__file__).resolve().parents[1] / "assets" / "thonmarabu_pos.ico"
    if icon_path.is_file():
        app.setWindowIcon(QIcon(str(icon_path)))
    database_path = get_database_path()
    if not database_path.exists():
        selected_path = _first_run_database_choice(database_path)
        if selected_path is None:
            return
        database_path = selected_path
    try:
        prepare_database(database_path=database_path)
    except DatabaseMigrationStateError as error:
        logger.error("Startup refused a database that requires an explicit choice: %s", error)
        selected_path = _select_separate_database(database_path, error)
        if selected_path is None:
            return
        database_path = selected_path
    except Exception as error:
        logger.exception("POS startup failed")
        QMessageBox.critical(
            None,
            "Database needs attention",
            f"The POS did not change the configured database.\n\n{error}",
        )
        return

    verification_factory = create_session_factory(database_path)
    try:
        with verification_factory() as verification_session:
            chain_failure = verify_chain(verification_session)
    finally:
        verification_factory.kw["bind"].dispose()
    if chain_failure is not None:
        logger.critical(
            "Financial chain verification failed at row %s: %s",
            chain_failure.row_id,
            chain_failure.reason,
        )
        QMessageBox.critical(
            None,
            "Financial records need Owner attention",
            "The saved financial records did not pass integrity verification. "
            f"The first failure is at record {chain_failure.row_id}. Contact the Owner "
            "before continuing; no new financial operation was started.",
        )
        return

    session_factory = create_session_factory(database_path)
    app.aboutToQuit.connect(session_factory.kw["bind"].dispose)

    windows: list[MainWindow] = []

    def open_main(auth_session) -> None:
        window = MainWindow(auth_session, session_factory=session_factory)
        windows.append(window)

        def on_closed() -> None:
            if window in windows:
                windows.remove(window)
            login.reset_for_logout()
            login.show()

        window.closed.connect(on_closed)
        window.show()
        login.hide()

    login = LoginWindow(session_factory=session_factory, on_authenticated=open_main)
    login.show()
    app.exec()


if __name__ == "__main__":
    main()
