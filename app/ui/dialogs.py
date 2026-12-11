from __future__ import annotations

from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from app.ui.components import heading


def fit_dialog_to_screen(
    dialog: QDialog, preferred_width: int, preferred_height: int | None = None
) -> None:
    """Cap dialog dimensions so it stays usable under 125%-200% Windows scaling."""
    screen = dialog.screen() or QApplication.primaryScreen()
    if screen is None:
        if preferred_height is not None:
            dialog.resize(preferred_width, preferred_height)
        else:
            dialog.setMinimumWidth(preferred_width)
        return
    available = screen.availableGeometry()
    max_width = max(320, available.width() - 32)
    max_height = max(260, available.height() - 32)
    dialog.setMinimumWidth(min(preferred_width, max_width))
    if preferred_height is not None:
        dialog.resize(min(preferred_width, max_width), min(preferred_height, max_height))


class SecretPrompt(QDialog):
    def __init__(self, title: str, fields: list[tuple[str, str]], parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle(title)
        fit_dialog_to_screen(self, 430)
        self.inputs: dict[str, QLineEdit] = {}
        outer = QVBoxLayout(self)
        outer.setContentsMargins(18, 16, 18, 16)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        body = QWidget()
        layout = QVBoxLayout(body)
        layout.setContentsMargins(4, 4, 4, 4)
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
        scroll.setWidget(body)
        outer.addWidget(scroll, 1)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Cancel | QDialogButtonBox.StandardButton.Ok
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        outer.addWidget(buttons)

    def values(self) -> dict[str, str]:
        return {key: entry.text() for key, entry in self.inputs.items()}


class ReasonPrompt(QDialog):
    def __init__(self, title: str, label: str, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle(title)
        fit_dialog_to_screen(self, 440)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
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
        fit_dialog_to_screen(self, 440)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(18, 16, 18, 16)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        body = QWidget()
        layout = QVBoxLayout(body)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.addWidget(heading("Choose a new password", "First sign-in"))
        info = QLabel("This account must change its temporary password before continuing.")
        info.setWordWrap(True)
        layout.addWidget(info)
        self.current = QLineEdit()
        self.current.setEchoMode(QLineEdit.EchoMode.Password)
        self.current.setAccessibleName("Current password")
        self.new = QLineEdit()
        self.new.setEchoMode(QLineEdit.EchoMode.Password)
        self.new.setMaxLength(6)
        self.new.setPlaceholderText("4 to 6 digits (0-9)")
        self.new.setAccessibleName("New password")
        self.confirm = QLineEdit()
        self.confirm.setEchoMode(QLineEdit.EchoMode.Password)
        self.confirm.setMaxLength(6)
        self.confirm.setPlaceholderText("4 to 6 digits (0-9)")
        self.confirm.setAccessibleName("Confirm new password")
        form = QFormLayout()
        form.addRow("Current password", self.current)
        form.addRow("New password", self.new)
        form.addRow("Confirm password", self.confirm)
        layout.addLayout(form)
        scroll.setWidget(body)
        outer.addWidget(scroll, 1)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Cancel | QDialogButtonBox.StandardButton.Save
        )
        buttons.accepted.connect(self._accept_if_matching)
        buttons.rejected.connect(self.reject)
        outer.addWidget(buttons)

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
