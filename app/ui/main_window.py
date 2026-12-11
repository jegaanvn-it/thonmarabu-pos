# Service/database errors are caught at the operator-facing application boundary.
# ruff: noqa: BLE001

from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone
from typing import ClassVar

from PySide6.QtCore import QEasingCurve, QPropertyAnimation, Qt, QTimer, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QScrollArea,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)
from sqlalchemy.orm import sessionmaker

from app.services import auth_service, operations_query_service
from app.services.permissions import (
    ACCESS_OTHER_HELD_BILL,
    CLOSE_OTHER_SHIFT,
    CREATE_BILLS,
    FINALIZE_DAY,
    MANAGE_CATALOG,
    MANAGE_SETTINGS,
    MANAGE_USERS,
    TOGGLE_AVAILABILITY,
    VIEW_ALL_AUDIT,
    VIEW_BILL_HISTORY,
    VIEW_CATALOG,
    VIEW_OWN_SHIFT_SUMMARY,
    VIEW_SELECTED_AUDIT,
)
from app.services.session_state import AuthSession, resolve_session_user
from app.ui.audit_page import AuditLogsPage
from app.ui.components import nav_button
from app.ui.pages import (
    CatalogPage,
    DashboardPage,
    HeldBillsPage,
    PosPage,
    ReportsPage,
    SettingsPage,
    ShiftPage,
    UsersPage,
)
from app.ui.sales_history_page import SalesHistoryPage
from app.ui.theme import BRASS, GREEN, MUTED, PARCHMENT

IST = timezone(timedelta(hours=5, minutes=30), name="IST")


class MainWindow(QMainWindow):
    closed = Signal()
    PAGE_TITLES: ClassVar[dict[str, str]] = {
        "home": "Service at a glance",
        "pos": "Point of sale",
        "held": "Held bills",
        "catalog": "Dish book",
        "shifts": "Business day & shifts",
        "history": "Sales history",
        "reports": "Sales & close reports",
        "users": "Staff book",
        "audit": "Audit logs & integrity",
        "settings": "House settings",
    }

    def __init__(self, auth_session: AuthSession, *, session_factory: sessionmaker) -> None:
        super().__init__()
        self.auth_session = auth_session
        self.session_factory = session_factory
        self.current_bill_id: int | None = None
        with self.session_factory() as session:
            self.current_user = resolve_session_user(session, self.auth_session)
            self.actor_name = self.current_user.name
            self.actor_role = self.current_user.role.name
            self._permissions = {
                permission.permission_code for permission in self.current_user.role.permissions
            }
        self.setWindowTitle("THONMARABU POS · Counter")
        self.setMinimumSize(640, 440)
        screen = QApplication.primaryScreen()
        if screen is not None:
            available = screen.availableGeometry()
            self.resize(
                min(1440, max(640, available.width() - 16)),
                min(850, max(440, available.height() - 16)),
            )
        else:
            self.resize(1366, 768)

        central = QWidget()
        main = QHBoxLayout(central)
        main.setContentsMargins(0, 0, 0, 0)
        main.setSpacing(0)
        self.rail = self._build_rail()
        main.addWidget(self.rail)

        content = QWidget()
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(14, 10, 14, 12)
        content_layout.setSpacing(10)
        self.header = self._build_header()
        content_layout.addWidget(self.header)
        self.pages = QStackedWidget()
        self.pages.setObjectName("mainPages")
        self.page_opacity = QGraphicsOpacityEffect(self.pages)
        self.pages.setGraphicsEffect(self.page_opacity)
        self._page_transition: QPropertyAnimation | None = None
        self.page_index: dict[str, int] = {}
        self.page_widgets = {
            "home": DashboardPage(self),
            "pos": PosPage(self),
            "held": HeldBillsPage(self),
            "catalog": CatalogPage(self),
            "shifts": ShiftPage(self),
            "history": SalesHistoryPage(self),
            "reports": ReportsPage(self),
            "users": UsersPage(self),
            "audit": AuditLogsPage(self),
            "settings": SettingsPage(self),
        }
        for name, page in self.page_widgets.items():
            self.page_index[name] = self.pages.addWidget(page)
        content_layout.addWidget(self.pages, 1)
        main.addWidget(content, 1)
        self.setCentralWidget(central)

        self.nav_buttons = {}
        self._add_nav("home", "Overview", "home", None)
        self._add_nav("pos", "Point of sale", "pos", CREATE_BILLS)
        self._add_nav("held", "Held bills", "held", VIEW_BILL_HISTORY)
        self._add_nav("catalog", "Dish book", "catalog", VIEW_CATALOG)
        self._add_nav("shifts", "Shifts", "shift", "shift.manage_own")
        self._add_nav("history", "Sales history", "history", VIEW_OWN_SHIFT_SUMMARY)
        self._add_nav("reports", "Reports", "reports", VIEW_OWN_SHIFT_SUMMARY)
        self._add_nav("users", "Staff", "users", MANAGE_USERS)
        self._add_nav("audit", "Audit logs", "audit", (VIEW_ALL_AUDIT, VIEW_SELECTED_AUDIT))
        self._add_nav("settings", "Settings", "settings", MANAGE_SETTINGS)
        self.show_page("home")

        self.clock_timer = QTimer(self)
        self.clock_timer.timeout.connect(self._update_clock)
        self.clock_timer.start(1000)
        self.session_timer = QTimer(self)
        self.session_timer.timeout.connect(self._check_session)
        self.session_timer.start(5000)
        self._update_clock()
        self._update_responsive_chrome()
        QShortcut(QKeySequence("Ctrl+1"), self, activated=lambda: self.show_page("home"))
        QShortcut(QKeySequence("Ctrl+2"), self, activated=lambda: self.show_page("pos"))
        QShortcut(QKeySequence("Ctrl+3"), self, activated=lambda: self.show_page("held"))

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._update_responsive_chrome()

    def _update_responsive_chrome(self) -> None:
        if hasattr(self, "rail"):
            self.rail.setFixedWidth(174 if self.width() < 960 else 206)
        if hasattr(self, "clock_status"):
            self.clock_status.setVisible(self.width() >= 780)
        if hasattr(self, "business_status"):
            self.business_status.setVisible(self.width() >= 720)

    @property
    def is_owner(self) -> bool:
        return self.actor_role == "Owner"

    @property
    def can_close_day(self) -> bool:
        return FINALIZE_DAY in self._permissions

    @property
    def can_manage_catalog(self) -> bool:
        return MANAGE_CATALOG in self._permissions

    @property
    def can_toggle_availability(self) -> bool:
        return TOGGLE_AVAILABILITY in self._permissions

    @property
    def can_access_other_bills(self) -> bool:
        return ACCESS_OTHER_HELD_BILL in self._permissions

    @property
    def can_reprint_bill(self) -> bool:
        return "billing.reprint" in self._permissions

    @property
    def can_close_other_shift(self) -> bool:
        return CLOSE_OTHER_SHIFT in self._permissions

    def _build_rail(self) -> QFrame:
        rail = QFrame()
        rail.setObjectName("panel")
        rail.setFixedWidth(206)
        rail.setStyleSheet(
            "QFrame#panel { background:#201e19; border:0; border-right:1px solid #524a3a; border-radius:0; }"
        )
        self.rail_layout = QVBoxLayout(rail)
        self.rail_layout.setContentsMargins(10, 12, 10, 12)
        self.rail_layout.setSpacing(6)
        monogram = QLabel("T")
        monogram.setAlignment(Qt.AlignmentFlag.AlignCenter)
        monogram.setStyleSheet(
            f"font: bold 32px Georgia; color:{BRASS}; padding:5px; border:1px solid #524a3a;"
        )
        self.rail_layout.addWidget(monogram)
        brand = QLabel("THONMARABU\nSuvigaara Unavagam")
        brand.setAlignment(Qt.AlignmentFlag.AlignCenter)
        brand.setWordWrap(True)
        brand.setStyleSheet(f"font: bold 13px Georgia; color:{PARCHMENT}; padding:6px 2px 8px;")
        self.rail_layout.addWidget(brand)
        separator = QFrame()
        separator.setFrameShape(QFrame.Shape.HLine)
        separator.setStyleSheet("background:#a9653e; max-height:2px;")
        self.rail_layout.addWidget(separator)

        nav_scroll = QScrollArea()
        nav_scroll.setWidgetResizable(True)
        nav_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        nav_container = QWidget()
        self.nav_layout = QVBoxLayout(nav_container)
        self.nav_layout.setContentsMargins(0, 4, 0, 4)
        self.nav_layout.setSpacing(4)
        self.nav_layout.addStretch(1)
        nav_scroll.setWidget(nav_container)
        self.rail_layout.addWidget(nav_scroll, 1)

        note = QLabel("LOCAL POS\nOffline-first")
        note.setAlignment(Qt.AlignmentFlag.AlignCenter)
        note.setObjectName("muted")
        self.rail_layout.addWidget(note)
        return rail

    def _build_header(self) -> QWidget:
        header = QFrame()
        header.setObjectName("panel")
        layout = QHBoxLayout(header)
        layout.setContentsMargins(12, 8, 12, 8)
        self.screen_title = QLabel("Overview")
        self.screen_title.setStyleSheet("font-size:16px;font-weight:700;")
        self.business_status = QLabel("Business day · checking")
        self.business_status.setObjectName("muted")
        self.shift_status = QLabel("Shift · checking")
        self.shift_status.setObjectName("muted")
        self.employee_status = QLabel(f"{self.actor_name} · {self.actor_role}")
        self.employee_status.setStyleSheet(f"font-weight:700;color:{BRASS};")
        self.clock_status = QLabel("--:--:--")
        self.clock_status.setAccessibleName("India local time")
        self.logout_button = nav_button("Sign out", "logout")
        self.logout_button.setCheckable(False)
        self.logout_button.setMinimumHeight(38)
        self.logout_button.clicked.connect(self.logout)
        layout.addWidget(self.screen_title, 2)
        layout.addWidget(self.business_status, 2)
        layout.addWidget(self.shift_status, 1)
        layout.addWidget(self.employee_status, 2)
        layout.addWidget(self.clock_status)
        layout.addWidget(self.logout_button)
        return header

    def _add_nav(
        self, page: str, label: str, icon: str, permission: str | tuple[str, ...] | None
    ) -> None:
        if permission is not None:
            required = (permission,) if isinstance(permission, str) else permission
            if not any(code in self._permissions for code in required):
                return
        control = nav_button(label, icon)
        control.setMinimumHeight(42)
        control.clicked.connect(lambda _checked=False, name=page: self.show_page(name))
        self.nav_layout.insertWidget(self.nav_layout.count() - 1, control)
        self.nav_buttons[page] = control

    def call_service(self, function, **kwargs):
        with self.session_factory() as session:
            actor = resolve_session_user(session, self.auth_session)
            return function(session, actor=actor, **kwargs)

    def perform(self, function, *args, **kwargs) -> bool:
        try:
            if args:
                function(*args, **kwargs)
            elif callable(function) and getattr(function, "__name__", "") == "<lambda>":
                function()
            else:
                self.call_service(function, **kwargs)
            return True
        except Exception as error:
            self.show_error(error)
            return False

    def logout_session(self, auth_session: AuthSession) -> None:
        try:
            with self.session_factory() as session:
                auth_service.logout(session, auth_session)
        except Exception:
            auth_session.logout()

    def show_error(self, error: Exception) -> None:
        QMessageBox.warning(self, "Action could not be completed", str(error))

    def show_page(self, name: str) -> None:
        if name not in self.page_index or name not in self.nav_buttons:
            return
        self.pages.setCurrentIndex(self.page_index[name])
        self.screen_title.setText(self.PAGE_TITLES[name])
        for key, nav in self.nav_buttons.items():
            nav.setChecked(key == name)
        self.refresh_current_page()
        self._refresh_header_status()
        if self._page_transition is not None:
            self._page_transition.stop()
        self._page_transition = QPropertyAnimation(self.page_opacity, b"opacity", self)
        self._page_transition.setDuration(110)
        self._page_transition.setStartValue(0.88)
        self._page_transition.setEndValue(1.0)
        self._page_transition.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._page_transition.start()

    def refresh_current_page(self) -> None:
        widget = self.pages.currentWidget()
        refresh = getattr(widget, "refresh", None)
        if callable(refresh):
            try:
                refresh()
            except Exception as error:
                self.show_error(error)

    def refresh_all(self) -> None:
        self.refresh_current_page()
        self._refresh_header_status()

    def _refresh_header_status(self) -> None:
        try:
            day, shift, _visible = self.call_service(
                operations_query_service.get_operational_status
            )
        except Exception:
            return
        self.business_status.setText(
            f"Business day · {day.business_date:%d %b}" if day else "Business day · closed"
        )
        self.shift_status.setText("Shift · open" if shift else "Shift · closed")
        self.shift_status.setStyleSheet(f"color:{GREEN if shift else MUTED};")

    def _update_clock(self) -> None:
        self.clock_status.setText(datetime.now(UTC).astimezone(IST).strftime("%H:%M:%S · IST"))

    def _check_session(self) -> None:
        try:
            auth_service.validate_session(self.auth_session, touch=False)
        except Exception:
            self.logout()

    def open_bill(self, bill_id: int) -> None:
        self.current_bill_id = bill_id
        self.show_page("pos")

    def logout(self) -> None:
        self.session_timer.stop()
        self.clock_timer.stop()
        self.logout_session(self.auth_session)
        self.close()

    def closeEvent(self, event) -> None:
        if not self.auth_session.logged_out:
            self.logout_session(self.auth_session)
        self.closed.emit()
        event.accept()
