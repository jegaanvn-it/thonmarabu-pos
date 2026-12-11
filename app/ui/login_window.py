# Service-layer exceptions are displayed here at the UI boundary.
# ruff: noqa: BLE001

from __future__ import annotations

from collections.abc import Callable
from datetime import date

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication,
    QDateEdit,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app import models
from app.services import auth_service
from app.services.session_state import AuthSession
from app.ui.components import button, heading, panel
from app.ui.dialogs import PasswordChangeDialog, SecretPrompt
from app.ui.theme import BRASS, COPPER, PARCHMENT


class LoginWindow(QMainWindow):
    def __init__(
        self,
        *,
        session_factory: sessionmaker,
        on_authenticated: Callable[[AuthSession], None],
    ) -> None:
        super().__init__()
        self.session_factory = session_factory
        self.on_authenticated = on_authenticated
        self._recovery_key: str | None = None
        self.setWindowTitle("THONMARABU POS · Staff entrance")
        self.setMinimumSize(420, 340)
        screen = QApplication.primaryScreen()
        if screen is not None:
            available = screen.availableGeometry()
            self.resize(min(780, max(440, available.width() - 24)), min(680, max(350, available.height() - 24)))
        else:
            self.resize(740, 660)

        root = QWidget()
        root_layout = QHBoxLayout(root)
        root_layout.setContentsMargins(18, 18, 18, 18)
        root_layout.setSpacing(14)
        self.identity_panel = self._identity_panel()
        root_layout.addWidget(self.identity_panel, 1)

        self.stack = QStackedWidget()
        self.stack.addWidget(self._login_panel())
        self.stack.addWidget(self._setup_panel())
        self.stack.addWidget(self._recovery_panel())

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(self.stack)
        root_layout.addWidget(scroll, 2)
        self.setCentralWidget(root)
        self._refresh_setup_state()
        self._update_responsive_layout()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._update_responsive_layout()

    def _update_responsive_layout(self) -> None:
        if hasattr(self, "identity_panel"):
            self.identity_panel.setVisible(self.width() >= 700)

    def _identity_panel(self) -> QWidget:
        frame = panel()
        frame.setMinimumWidth(220)
        layout = QVBoxLayout(frame)
        layout.setContentsMargins(20, 22, 20, 22)
        mark = QLabel("T")
        mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
        mark.setStyleSheet(
            f"font-family: Georgia; font-size: 68px; color: {BRASS}; border: 1px solid #524a3a;"
            " padding: 10px;"
        )
        layout.addWidget(mark)
        title = QLabel("THONMARABU\nSuvigaara Unavagam")
        title.setStyleSheet(f"font: bold 20px Georgia; color: {PARCHMENT};")
        layout.addWidget(title)
        line = QFrame()
        line.setFrameShape(QFrame.Shape.HLine)
        line.setStyleSheet(f"color:{COPPER}; background:{COPPER}; max-height:2px;")
        layout.addWidget(line)
        descriptor = QLabel("A considered counter for a proud Tamil kitchen.")
        descriptor.setWordWrap(True)
        descriptor.setObjectName("muted")
        layout.addWidget(descriptor)
        layout.addStretch(1)
        label = QLabel("LOCAL  ·  OFFLINE FIRST  ·  STAFF ACCESS")
        label.setObjectName("eyebrow")
        label.setWordWrap(True)
        layout.addWidget(label)
        return frame

    def _login_panel(self) -> QWidget:
        frame = panel()
        layout = QVBoxLayout(frame)
        layout.setContentsMargins(24, 22, 24, 22)
        layout.addWidget(
            heading("Welcome back", "Staff sign-in", "Use your staff code and password.")
        )
        form = QFormLayout()
        self.login_code = QLineEdit()
        self.login_code.setAccessibleName("Staff code")
        self.login_password = QLineEdit()
        self.login_password.setAccessibleName("Password")
        self.login_password.setPlaceholderText("4 to 6 digits (0-9)")
        self.login_password.setEchoMode(QLineEdit.EchoMode.Password)
        self.login_password.returnPressed.connect(self._login)
        form.addRow("Staff code", self.login_code)
        form.addRow("Password", self.login_password)
        layout.addLayout(form)
        self.login_error = QLabel("")
        self.login_error.setWordWrap(True)
        self.login_error.setStyleSheet("color:#d28a79;")
        layout.addWidget(self.login_error)
        login = button("Sign in", accent=True)
        login.clicked.connect(self._login)
        layout.addWidget(login)
        self.setup_link = QPushButton("First run · Create the Owner account")
        self.setup_link.setFlat(True)
        self.setup_link.setAccessibleName("Create first Owner account")
        self.setup_link.clicked.connect(lambda: self.stack.setCurrentIndex(1))
        layout.addWidget(self.setup_link)
        self.owner_recovery_link = QPushButton("Reset Owner password with recovery key")
        self.owner_recovery_link.setFlat(True)
        self.owner_recovery_link.setAccessibleName("Reset Owner password with recovery key")
        self.owner_recovery_link.clicked.connect(self._recover_owner_password)
        layout.addWidget(self.owner_recovery_link)
        layout.addStretch(1)
        foot = QLabel("Sales receipts · NOT A TAX INVOICE")
        foot.setObjectName("eyebrow")
        layout.addWidget(foot)
        return frame

    def _setup_panel(self) -> QWidget:
        frame = panel()
        layout = QVBoxLayout(frame)
        layout.setContentsMargins(24, 22, 24, 22)
        layout.addWidget(
            heading("Set up your Owner account", "First run", "No default credentials are created.")
        )
        form = QFormLayout()
        self.setup_code = QLineEdit()
        self.setup_code.setAccessibleName("Owner staff code")
        self.setup_name = QLineEdit()
        self.setup_name.setAccessibleName("Owner name")
        self.setup_password = QLineEdit()
        self.setup_password.setEchoMode(QLineEdit.EchoMode.Password)
        self.setup_password.setMaxLength(6)
        self.setup_password.setPlaceholderText("4 to 6 digits (0-9)")
        self.setup_password.setAccessibleName("Owner password")
        self.setup_password_confirm = QLineEdit()
        self.setup_password_confirm.setEchoMode(QLineEdit.EchoMode.Password)
        self.setup_password_confirm.setMaxLength(6)
        self.setup_password_confirm.setPlaceholderText("4 to 6 digits (0-9)")
        self.setup_password_confirm.setAccessibleName("Confirm Owner password")
        self.setup_joining = QDateEdit()
        self.setup_joining.setCalendarPopup(True)
        self.setup_joining.setDate(date.today())
        self.setup_joining.setAccessibleName("Joining date")
        self.setup_joining.lineEdit().setAccessibleName("Joining date")
        form.addRow("Staff code", self.setup_code)
        form.addRow("Name", self.setup_name)
        form.addRow("Password", self.setup_password)
        form.addRow("Confirm password", self.setup_password_confirm)
        form.addRow("Joining date", self.setup_joining)
        layout.addLayout(form)
        self.setup_error = QLabel("")
        self.setup_error.setWordWrap(True)
        self.setup_error.setStyleSheet("color:#d28a79;")
        layout.addWidget(self.setup_error)
        create = button("Create Owner account", accent=True)
        create.clicked.connect(self._create_owner)
        layout.addWidget(create)
        back = QPushButton("Back to staff sign-in")
        back.setAccessibleName("Back to staff sign-in")
        back.clicked.connect(lambda: self.stack.setCurrentIndex(0))
        layout.addWidget(back)
        layout.addStretch(1)
        return frame

    def _recovery_panel(self) -> QWidget:
        frame = panel()
        layout = QVBoxLayout(frame)
        layout.setContentsMargins(24, 22, 24, 22)
        layout.addWidget(
            heading("Save the recovery key", "Shown once", "Store it away from this computer.")
        )
        note = QLabel(
            "Copy this key to secure offline storage. Confirm by entering the exact key below."
        )
        note.setWordWrap(True)
        layout.addWidget(note)
        self.recovery_display = QPlainTextEdit()
        self.recovery_display.setReadOnly(True)
        self.recovery_display.setMaximumHeight(90)
        self.recovery_display.setAccessibleName("One-time recovery key")
        layout.addWidget(self.recovery_display)
        self.recovery_confirm = QLineEdit()
        self.recovery_confirm.setAccessibleName("Confirm saved recovery key")
        self.recovery_confirm.setPlaceholderText("Enter the key after saving it")
        layout.addWidget(self.recovery_confirm)
        self.recovery_error = QLabel("")
        self.recovery_error.setStyleSheet("color:#d28a79;")
        layout.addWidget(self.recovery_error)
        confirm = button("Confirm saved key", accent=True)
        confirm.clicked.connect(self._confirm_recovery_key)
        layout.addWidget(confirm)
        layout.addStretch(1)
        return frame

    def _refresh_setup_state(self) -> None:
        with self.session_factory() as session:
            needed = auth_service.first_run_setup_required(session)
        self.setup_link.setVisible(needed)
        self.owner_recovery_link.setVisible(not needed)
        if needed:
            self.stack.setCurrentIndex(1)
        else:
            self.stack.setCurrentIndex(0)

    def reset_for_logout(self) -> None:
        self.login_password.clear()
        self.login_error.clear()
        self._refresh_setup_state()
        self.login_code.setFocus()

    def _create_owner(self) -> None:
        if self.setup_password.text() != self.setup_password_confirm.text():
            self.setup_error.setText("The passwords do not match.")
            return
        try:
            with self.session_factory() as session:
                result = auth_service.bootstrap_first_owner(
                    session,
                    user_code=self.setup_code.text().strip(),
                    name=self.setup_name.text().strip(),
                    password=self.setup_password.text(),
                    joining_date=self.setup_joining.date().toPython(),
                )
            self._recovery_key = result.recovery_key
            self.recovery_display.setPlainText(result.recovery_key)
            self.setup_password.clear()
            self.setup_password_confirm.clear()
            self.stack.setCurrentIndex(2)
        except Exception as error:
            self.setup_error.setText(str(error))

    def _confirm_recovery_key(self) -> None:
        if self._recovery_key is None:
            self.recovery_error.setText(
                "The displayed key is no longer available. Restart first-run setup."
            )
            return
        entered = self.recovery_confirm.text()
        try:
            with self.session_factory() as session:
                confirmed = auth_service.confirm_recovery_key(session, entered)
            if not confirmed:
                self.recovery_error.setText("The recovery key could not be confirmed.")
                return
            self._recovery_key = None
            self.recovery_display.clear()
            self.recovery_confirm.clear()
            self._refresh_setup_state()
            QMessageBox.information(
                self, "Setup complete", "The recovery key was confirmed. You can sign in now."
            )
        except Exception as error:
            self.recovery_error.setText(str(error))

    def _recover_owner_password(self) -> None:
        prompt = SecretPrompt(
            "Reset Owner password",
            [
                ("owner_code", "Owner staff code"),
                ("recovery_key", "Confirmed installation recovery key"),
                ("new_password", "New temporary password"),
            ],
            self,
        )
        prompt.inputs["owner_code"].setEchoMode(QLineEdit.EchoMode.Normal)
        prompt.inputs["new_password"].setMaxLength(6)
        prompt.inputs["new_password"].setPlaceholderText("4 to 6 digits (0-9)")
        if prompt.exec() != prompt.DialogCode.Accepted:
            return
        values = prompt.values()
        owner_code = values["owner_code"].strip()
        recovery_key = values["recovery_key"].strip()
        new_password = values["new_password"]
        if not owner_code or not recovery_key or not new_password:
            QMessageBox.warning(self, "Required", "Enter the Owner staff code, recovery key, and new password.")
            return
        try:
            with self.session_factory() as session:
                target = session.scalar(
                    select(models.User)
                    .join(models.Role)
                    .where(models.User.user_code == owner_code, models.Role.name == "Owner")
                )
                if target is None:
                    raise ValueError(f"Active Owner '{owner_code}' was not found.")
                replacement_key = auth_service.reset_owner_password_with_recovery_key(
                    session,
                    recovery_key=recovery_key,
                    target_owner_user_id=target.id,
                    new_password=new_password,
                )
            self._recovery_key = replacement_key
            self.recovery_display.setPlainText(replacement_key)
            self.stack.setCurrentIndex(2)
            QMessageBox.information(
                self,
                "Owner password reset",
                "The Owner password was reset and a new recovery key was issued. "
                "Save and confirm the new recovery key, then sign in with the temporary password.",
            )
        except Exception as error:
            QMessageBox.warning(self, "Recovery failed", str(error))

    def _login(self) -> None:
        try:
            with self.session_factory() as session:
                auth_session = auth_service.login(
                    session,
                    user_code=self.login_code.text().strip(),
                    password=self.login_password.text(),
                )
                if auth_session.must_change_password:
                    dialog = PasswordChangeDialog(self)
                    if dialog.exec() != PasswordChangeDialog.DialogCode.Accepted:
                        auth_service.logout(session, auth_session)
                        return
                    current_password, new_password = dialog.values()
                    auth_service.change_password(
                        session,
                        auth_session,
                        current_password=current_password,
                        new_password=new_password,
                    )
                    auth_session.must_change_password = False
            self.login_password.clear()
            self.login_error.clear()
            self.on_authenticated(auth_session)
        except Exception as error:
            self.login_password.clear()
            self.login_error.setText(str(error))
