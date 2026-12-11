from __future__ import annotations

import os
from datetime import UTC, date, datetime, timedelta

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QComboBox, QDateEdit, QLineEdit, QPushButton, QSpinBox
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import NullPool

from app import models
from app.database.base import Base
from app.database.sqlite_pragmas import configure_sqlite_engine
from app.services.credential_security import hash_password
from app.services.permissions import SRS_ROLE_PERMISSIONS
from app.services.session_state import start_auth_session
from app.ui.login_window import LoginWindow
from app.ui.main_window import MainWindow
from app.ui.theme import BRASS, CHARCOAL, GREEN, MUTED, PARCHMENT, apply_theme


@pytest.fixture(scope="module")
def qt_app():
    app = QApplication.instance() or QApplication([])
    apply_theme(app)
    return app


@pytest.fixture
def owner_window(tmp_path, qt_app, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "localappdata"))
    db_file = tmp_path / "ui.db"
    monkeypatch.setenv("THONMARABU_DATABASE_PATH", str(db_file))
    engine = configure_sqlite_engine(
        create_engine(
            f"sqlite+pysqlite:///{db_file.as_posix()}",
            poolclass=NullPool,
        )
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    with factory() as session:
        role = models.Role(name="Owner")
        session.add(role)
        session.flush()
        session.add_all(
            models.RolePermission(role=role, permission_code=code)
            for code in SRS_ROLE_PERMISSIONS["Owner"]
        )
        session.add(
            models.BillingSettings(
                id=1,
                max_quantity_per_line=99,
            )
        )
        session.add(models.DiscountPolicy(role=role, max_discount_basis_points=None))
        owner = models.User(
            user_code="OWNER",
            name="Test Owner",
            password_hash=hash_password("Temporary-Test-Password-123!"),
            role=role,
            joining_date=date.today(),
            is_active=True,
            must_change_password=False,
        )
        session.add(owner)
        session.commit()
        owner_id = owner.id
    auth_session = start_auth_session(
        user_id=owner_id,
        now=datetime.now(UTC),
        idle_timeout=timedelta(minutes=5),
        must_change_password=False,
    )
    window = MainWindow(auth_session, session_factory=factory)
    yield window, factory, qt_app
    window.close()
    auth_session.logout()
    engine.dispose()


def test_first_run_login_exposes_owner_setup_without_default_credentials(tmp_path, qt_app):
    engine = configure_sqlite_engine(
        create_engine(
            f"sqlite+pysqlite:///{(tmp_path / 'empty.db').as_posix()}",
            poolclass=NullPool,
        )
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    login = LoginWindow(session_factory=factory, on_authenticated=lambda _auth: None)
    assert login.stack.currentIndex() == 1
    assert login.setup_code.accessibleName() == "Owner staff code"
    assert login.setup_code.text() == ""
    assert login.setup_password.accessibleName() == "Owner password"
    assert login.setup_password.echoMode().name == "Password"
    login.resize(683, 364)
    login.show()
    qt_app.processEvents()
    assert login.width() == 683 and login.height() == 364
    assert not login.identity_panel.isVisible()
    login.resize(1366, 768)
    qt_app.processEvents()
    assert login.identity_panel.isVisible()
    assert login.grab().save(str(tmp_path / "first-owner-setup-1366.png"))
    login.stack.setCurrentIndex(0)
    qt_app.processEvents()
    assert login.grab().save(str(tmp_path / "staff-sign-in-1366.png"))
    login.close()
    engine.dispose()


def test_main_window_has_role_navigation_touch_controls_and_resizes(owner_window, tmp_path):
    window, _factory, app = owner_window
    window.show()
    window.resize(910, 485)
    app.processEvents()
    assert window.width() == 910 and window.height() == 485
    window.resize(1092, 582)
    app.processEvents()
    assert window.width() == 1092 and window.height() == 582
    window.resize(1366, 768)
    app.processEvents()
    assert window.width() == 1366
    assert window.height() == 768
    assert window.pages.count() == 10
    assert {
        "home",
        "pos",
        "held",
        "catalog",
        "shifts",
        "history",
        "reports",
        "users",
        "audit",
        "settings",
    } <= set(window.nav_buttons)
    assert all(control.accessibleName() for control in window.findChildren(QPushButton))
    fields = (
        window.findChildren(QLineEdit)
        + window.findChildren(QComboBox)
        + window.findChildren(QDateEdit)
        + window.findChildren(QSpinBox)
    )
    missing_names = [
        (
            control.metaObject().className(),
            getattr(control, "placeholderText", lambda: "")(),
            control.parentWidget().metaObject().className() if control.parentWidget() else "",
        )
        for control in fields
        if not control.accessibleName()
    ]
    assert not missing_names, missing_names
    assert _contrast_ratio(MUTED, CHARCOAL) >= 4.5
    assert _contrast_ratio(PARCHMENT, CHARCOAL) >= 4.5
    assert _contrast_ratio(BRASS, CHARCOAL) >= 4.5
    assert _contrast_ratio(GREEN, CHARCOAL) >= 4.5
    assert window.grab().toImage().isNull() is False

    screen_names = (
        "home",
        "pos",
        "held",
        "catalog",
        "shifts",
        "history",
        "reports",
        "users",
        "audit",
        "settings",
    )
    for screen in screen_names:
        window.show_page(screen)
        app.processEvents()
        assert window.grab().save(str(tmp_path / f"{screen}-1366.png"))

    window.show_page("pos")
    app.processEvents()
    page = window.page_widgets["pos"]
    empty_states = [
        label
        for label in page.findChildren(type(page.total_label))
        if label.text() == "No available dishes match this search." and label.isVisible()
    ]
    assert len(empty_states) == 1
    page.refresh_products()
    app.processEvents()
    empty_states = [
        label
        for label in page.findChildren(type(page.total_label))
        if label.text() == "No available dishes match this search." and label.isVisible()
    ]
    assert len(empty_states) == 1
    assert page.total_label.accessibleName() == "Final draft total"
    assert page.print_receipt_button.accessibleName() == "Preview draft receipt"
    assert page.new_counter.minimumHeight() >= 42
    assert page.hold_button.minimumHeight() >= 42
    assert page.search.accessibleName() == "Search dishes by code or name"
    assert any(
        "NOT A TAX INVOICE" in label.text() for label in page.findChildren(type(page.total_label))
    )
    window.show_page("settings")
    settings = window.page_widgets["settings"]
    assert settings.settings_scroll.widget() is settings.settings_content
    assert settings.preview_width.accessibleName() == "Receipt preview width"
    assert settings.preview_width.findData(58) >= 0
    assert settings.preview_width.findData(80) >= 0
    assert "Physical printing will be available in a future release" in settings.printing_notice.text()
    assert settings.create_backup_button.accessibleName() == "Create encrypted backup"
    assert settings.backup_history.accessibleName() == "Recent encrypted backup files"
    assert settings.restore_backup_button.accessibleName() == "Restore backup to a new file"
    assert all("Loading" not in label.text() for label in settings.policy_labels.values())
    assert "Not configured" in settings.policy_labels["Cashier"].text()
    assert settings.policy_labels["Owner"].text() == "Owner · Unrestricted"
    users = window.page_widgets["users"]
    assert users.joining_date.date().toPython() == date.today()

    QTest.keyClick(window, Qt.Key.Key_1, Qt.KeyboardModifier.ControlModifier)
    app.processEvents()
    assert window.pages.currentWidget() is window.page_widgets["home"]
    window.resize(1600, 900)
    app.processEvents()
    assert window.size().width() == 1600 and window.size().height() == 900
    for screen in screen_names:
        window.show_page(screen)
        app.processEvents()
        assert window.grab().save(str(tmp_path / f"{screen}-1600.png"))
    window.resize(1920, 1080)
    app.processEvents()
    assert window.size().width() == 1920 and window.size().height() == 1080
    assert window.grab().toImage().isNull() is False
    for screen in screen_names:
        window.show_page(screen)
        app.processEvents()
        assert window.grab().save(str(tmp_path / f"{screen}-1920.png"))


def _contrast_ratio(foreground: str, background: str) -> float:
    def luminance(color: str) -> float:
        channels = [int(color[index : index + 2], 16) / 255 for index in (1, 3, 5)]
        linear = [
            channel / 12.92 if channel <= 0.04045 else ((channel + 0.055) / 1.055) ** 2.4
            for channel in channels
        ]
        return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]

    first, second = luminance(foreground), luminance(background)
    return (max(first, second) + 0.05) / (min(first, second) + 0.05)
