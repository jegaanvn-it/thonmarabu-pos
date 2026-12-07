from __future__ import annotations

import hashlib
import sqlite3
from pathlib import Path

from app import main as app_main
from app.database.startup import DatabaseMigrationStateError, inspect_existing_database


def test_unversioned_database_offer_prepares_only_a_separate_new_file(tmp_path, monkeypatch):
    existing_path = tmp_path / "shop.db"
    with sqlite3.connect(existing_path) as connection:
        connection.execute("CREATE TABLE legacy (value TEXT)")
        connection.execute("INSERT INTO legacy VALUES ('keep')")
    existing_hash = hashlib.sha256(existing_path.read_bytes()).hexdigest()

    selected_path = tmp_path / "development.db"
    calls: list[tuple[str, Path]] = []
    informative_messages: list[str] = []

    class FakeMessageBox:
        class Icon:
            Warning = object()

        class ButtonRole:
            AcceptRole = object()
            RejectRole = object()
            ActionRole = object()

        def __init__(self):
            self.buttons = []

        def setIcon(self, _icon):
            pass

        def setWindowTitle(self, _title):
            pass

        def setText(self, _text):
            pass

        def setInformativeText(self, text):
            informative_messages.append(text)

        def addButton(self, label, _role):
            button = object()
            self.buttons.append((label, button))
            return button

        def setDefaultButton(self, _button):
            pass

        def exec(self):
            pass

        def clickedButton(self):
            return self.buttons[0][1]

        @staticmethod
        def warning(*_args):
            raise AssertionError("the new, unused database path should be accepted")

        @staticmethod
        def critical(*_args):
            raise AssertionError("database setup should succeed")

        @staticmethod
        def information(*_args):
            pass

    class FakeFileDialog:
        class Option:
            DontConfirmOverwrite = object()

        @staticmethod
        def getSaveFileName(*_args, **_kwargs):
            return str(selected_path), "SQLite database (*.db)"

    monkeypatch.setattr(app_main, "QMessageBox", FakeMessageBox)
    monkeypatch.setattr(app_main, "QFileDialog", FakeFileDialog)
    real_prepare_database = app_main.prepare_database

    def capture_prepare(*, database_path):
        calls.append(("prepare", database_path))
        return real_prepare_database(database_path=database_path)

    def capture_remember(path):
        calls.append(("remember", path))

    monkeypatch.setattr(app_main, "prepare_database", capture_prepare)
    monkeypatch.setattr(app_main, "remember_database_path", capture_remember)

    error = DatabaseMigrationStateError(inspect_existing_database(existing_path), "head")
    result = app_main._select_separate_database(existing_path, error)

    assert result == selected_path.resolve()
    assert calls == [
        ("prepare", selected_path.resolve()),
        ("remember", selected_path.resolve()),
    ]
    assert "left untouched" in informative_messages[0]
    assert "unused file for a fresh development database" in informative_messages[0]
    assert hashlib.sha256(existing_path.read_bytes()).hexdigest() == existing_hash
    assert selected_path.resolve() != existing_path.resolve()
