from __future__ import annotations

from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QVBoxLayout,
    QWidget,
)

from app.ui.components import heading


class SecretPrompt(QDialog):
    def __init__(self, title: str, fields: list[tuple[str, str]], parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(430)
        self.inputs: dict[str, QLineEdit] = {}
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 22)
        layout.addWidget(heading(title, "Secure confirmation"))
        form = QFormLayout()
        for key, label in fields:
            entry = QLineEdit()
            entry.setObjectName(key)
            entry.setAccessibleName(label)
            entry.setPlaceholderText(label)
            entry.setEchoMode(QLineEdit.EchoMode.Password)
            self.inputs[key] = entry
            form.addRow(label, entry)
        layout.addLayout(form)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Cancel | QDialogButtonBox.StandardButton.Ok
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def values(self) -> dict[str, str]:
        return {key: entry.text() for key, entry in self.inputs.items()}


class ReasonPrompt(QDialog):
    def __init__(self, title: str, label: str, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(440)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 22)
        layout.addWidget(heading(title, "Reason required"))
        self.editor = QPlainTextEdit()
        self.editor.setAccessibleName(label)
        self.editor.setPlaceholderText(label)
        self.editor.setMaximumHeight(100)
        layout.addWidget(self.editor)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Cancel | QDialogButtonBox.StandardButton.Ok
        )
        buttons.accepted.connect(self._accept_if_nonempty)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _accept_if_nonempty(self) -> None:
        if not self.editor.toPlainText().strip():
            QMessageBox.warning(self, "Reason required", "Enter a short reason to continue.")
            return
        self.accept()

    def reason(self) -> str:
        return self.editor.toPlainText().strip()


class PasswordChangeDialog(QDialog):
    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle("Change your password")
        self.setMinimumWidth(440)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 22)
        layout.addWidget(heading("Choose a new password", "First sign-in"))
        info = QLabel("This account must change its temporary password before continuing.")
        info.setWordWrap(True)
        layout.addWidget(info)
        self.current = QLineEdit()
        self.current.setEchoMode(QLineEdit.EchoMode.Password)
        self.current.setAccessibleName("Current password")
        self.new = QLineEdit()
        self.new.setEchoMode(QLineEdit.EchoMode.Password)
        self.new.setAccessibleName("New password")
        self.confirm = QLineEdit()
        self.confirm.setEchoMode(QLineEdit.EchoMode.Password)
        self.confirm.setAccessibleName("Confirm new password")
        form = QFormLayout()
        form.addRow("Current password", self.current)
        form.addRow("New password", self.new)
        form.addRow("Confirm password", self.confirm)
        layout.addLayout(form)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Cancel | QDialogButtonBox.StandardButton.Save
        )
        buttons.accepted.connect(self._accept_if_matching)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _accept_if_matching(self) -> None:
        if not self.current.text() or not self.new.text():
            QMessageBox.warning(self, "Required", "Enter the current and new password.")
        elif self.new.text() != self.confirm.text():
            QMessageBox.warning(self, "Passwords do not match", "Check the new password fields.")
        else:
            self.accept()

    def values(self) -> tuple[str, str]:
        return self.current.text(), self.new.text()


def confirm_action(parent: QWidget, title: str, message: str) -> bool:
    return (
        QMessageBox.question(
            parent,
            title,
            message,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        == QMessageBox.StandardButton.Yes
    )
