# Service/database errors are converted to concise operator feedback at this UI boundary.
# ruff: noqa: BLE001

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from uuid import uuid4

from PySide6.QtCore import Qt
from PySide6.QtGui import QFontDatabase, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDateEdit,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from app import models
from app.core.config import settings
from app.printing.printer_settings import (
    PrinterSettings,
    load_printer_settings,
    save_printer_settings,
)
from app.services import (
    audit_query_service,
    auth_service,
    backup_service,
    billing_service,
    business_day_service,
    category_service,
    operations_query_service,
    product_service,
    receipt_service,
    refund_service,
    sales_report_service,
    sales_service,
    shift_service,
    user_service,
)
from app.services.billing_errors import DiscountApprovalRequiredError
from app.ui.components import (
    FoodGlyph,
    button,
    heading,
    inline_separator,
    labelled_value,
    panel,
    parse_rupees,
    rupees,
    rupees_input,
)
from app.ui.dialogs import ReasonPrompt, SecretPrompt, confirm_action, fit_dialog_to_screen
from app.ui.receipt_preview import (
    prompt_record_refund,
    prompt_request_void,
    show_receipt_preview,
)
from app.ui.theme import BRASS, MUTED, PARCHMENT


def _page(title: str, eyebrow: str, description: str = "") -> QVBoxLayout:
    layout = QVBoxLayout()
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(13)
    layout.addWidget(heading(title, eyebrow, description))
    return layout


def _money_input(default: str = "0.00") -> QLineEdit:
    field = QLineEdit(default)
    field.setAccessibleName("Amount in rupees")
    field.setPlaceholderText("0.00")
    return field


def _ist_time(value) -> str:
    return value.astimezone(timezone(timedelta(hours=5, minutes=30))).strftime("%H:%M IST")


class DashboardPage(QWidget):
    def __init__(self, host) -> None:
        super().__init__()
        self.host = host
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(10)
        outer.addWidget(
            heading(
                "Service at a glance",
                "Operations",
                "Daily sales, payment summary, business-day and shift status for this installation.",
            )
        )
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        body = QWidget()
        layout = QVBoxLayout(body)
        layout.setContentsMargins(0, 0, 6, 0)
        layout.setSpacing(14)

        self.status_panel = panel()
        status_layout = QHBoxLayout(self.status_panel)
        status_layout.setContentsMargins(16, 14, 16, 14)
        self.day_label = QLabel("No business day is open")
        self.day_label.setWordWrap(True)
        self.day_label.setStyleSheet(f"font-size:19px;font-weight:700;color:{PARCHMENT};")
        self.shift_label = QLabel("No open shift")
        self.shift_label.setWordWrap(True)
        self.shift_label.setObjectName("muted")
        status_layout.addWidget(self.day_label, 2)
        status_layout.addWidget(inline_separator())
        status_layout.addWidget(self.shift_label, 2)
        layout.addWidget(self.status_panel)

        self.actions = QHBoxLayout()
        self.open_day = button("Open business day", accent=True)
        self.close_day = button("Close business day", danger=True)
        self.open_shift = button("Open my shift", positive=True)
        self.close_shift = button("Close my shift")
        self.actions.addWidget(self.open_day)
        self.actions.addWidget(self.close_day)
        self.actions.addWidget(self.open_shift)
        self.actions.addWidget(self.close_shift)
        layout.addLayout(self.actions)
        self.open_day.clicked.connect(self._open_day)
        self.close_day.clicked.connect(self._close_day)
        self.open_shift.clicked.connect(self._open_shift)
        self.close_shift.clicked.connect(self._close_shift)

        kpi_panel = panel()
        kpi_layout = QVBoxLayout(kpi_panel)
        kpi_layout.addWidget(QLabel("TODAY'S SALES AND PAYMENT SUMMARY (IST)"))
        self.kpi_grid = QGridLayout()
        self.kpi_grid.setSpacing(10)
        self.kpi_net_card = labelled_value("Net sales", "₹0.00")
        self.kpi_bills_card = labelled_value("Completed bills", "0 · avg ₹0.00")
        self.kpi_cash_card = labelled_value("Cash collected", "₹0.00")
        self.kpi_upi_card = labelled_value("UPI collected", "₹0.00")
        self.kpi_card_card = labelled_value("Card collected", "₹0.00")
        self.kpi_corrections_card = labelled_value("Discounts & refunds", "₹0.00 / ₹0.00")
        self._kpi_cards = [
            self.kpi_net_card,
            self.kpi_bills_card,
            self.kpi_cash_card,
            self.kpi_upi_card,
            self.kpi_card_card,
            self.kpi_corrections_card,
        ]
        for index, card in enumerate(self._kpi_cards):
            self.kpi_grid.addWidget(card, index // 3, index % 3)
        kpi_layout.addLayout(self.kpi_grid)

        quick_nav = QHBoxLayout()
        self.go_pos = button("Go to Point of Sale", accent=True)
        self.go_history = button("View sales history")
        self.go_reports = button("View full reports")
        self.go_pos.clicked.connect(lambda: self.host.show_page("pos"))
        self.go_history.clicked.connect(lambda: self.host.show_page("history"))
        self.go_reports.clicked.connect(lambda: self.host.show_page("reports"))
        quick_nav.addWidget(self.go_pos)
        quick_nav.addWidget(self.go_history)
        quick_nav.addWidget(self.go_reports)
        quick_nav.addStretch(1)
        kpi_layout.addLayout(quick_nav)
        layout.addWidget(kpi_panel)

        bills = panel(inset=True)
        bills_layout = QVBoxLayout(bills)
        bills_layout.addWidget(QLabel("YOUR OPEN DRAFTS AND HELD BILLS"))
        self.bill_list = QListWidget()
        self.bill_list.setAccessibleName("Your draft and held bills")
        self.bill_list.setMinimumHeight(130)
        self.bill_list.itemDoubleClicked.connect(self._open_bill)
        bills_layout.addWidget(self.bill_list)
        layout.addWidget(bills)
        layout.addStretch(1)
        scroll.setWidget(body)
        outer.addWidget(scroll, 1)

    @staticmethod
    def _set_card_value(card: QWidget, text: str) -> None:
        labels = card.findChildren(QLabel)
        if len(labels) >= 2:
            labels[1].setText(text)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if hasattr(self, "kpi_grid"):
            cols = 2 if self.width() < 900 else 3
            for index, card in enumerate(self._kpi_cards):
                self.kpi_grid.addWidget(card, index // cols, index % cols)

    def refresh(self) -> None:
        snapshot = self.host.call_service(operations_query_service.get_operational_status)
        day, own_shift, _ = snapshot
        self.day_label.setText(
            f"Business day open · {day.business_date:%A, %d %B %Y}"
            if day
            else "No business day is open"
        )
        self.shift_label.setText(
            f"Your shift open · since {_ist_time(own_shift.opened_at)}"
            if own_shift
            else "No open shift for you"
        )
        self.open_day.setEnabled(day is None and self.host.is_owner)
        self.close_day.setEnabled(day is not None and self.host.can_close_day)
        self.open_shift.setEnabled(day is not None and own_shift is None)
        self.close_shift.setEnabled(own_shift is not None)
        self.go_pos.setVisible("pos" in self.host.nav_buttons)
        self.go_history.setVisible("history" in self.host.nav_buttons)
        self.go_reports.setVisible("reports" in self.host.nav_buttons)

        report_date = (
            day.business_date
            if day is not None
            else datetime.now(timezone(timedelta(hours=5, minutes=30))).date()
        )
        report = self.host.call_service(
            sales_report_service.get_sales_report,
            start_date=report_date,
            end_date=report_date,
        )
        payments = report["payment_breakdown_paise"]
        self._set_card_value(self.kpi_net_card, rupees(report["net_sales_paise"]))
        self._set_card_value(
            self.kpi_bills_card,
            f"{report['completed_bill_count']} · avg {rupees(int(report['average_bill_paise']))}",
        )
        self._set_card_value(self.kpi_cash_card, rupees(payments["cash"]))
        self._set_card_value(self.kpi_upi_card, rupees(payments["upi"]))
        self._set_card_value(self.kpi_card_card, rupees(payments["card"]))
        self._set_card_value(
            self.kpi_corrections_card,
            f"{rupees(report['discounts_paise'])} / {rupees(report['refunds_paise'])} ({report['cancelled_bill_count']} void)",
        )

        self.bill_list.clear()
        for bill in self.host.call_service(billing_service.list_bills):
            if bill.status in {"draft", "held"}:
                self.bill_list.addItem(
                    f"{bill.bill_type.title()} · {bill.status.title()} · {rupees(bill.final_total_paise)} · v{bill.version}"
                )
                self.bill_list.item(self.bill_list.count() - 1).setData(
                    Qt.ItemDataRole.UserRole, bill.id
                )

    def _open_day(self) -> None:
        if self.host.perform(business_day_service.open_business_day):
            self.host.refresh_all()

    def _close_day(self) -> None:
        if confirm_action(
            self,
            "Close business day",
            "Close the open business day? Open shifts and any draft or held bills block this action.",
        ) and self.host.perform(business_day_service.close_business_day):
            self.host.refresh_all()

    def _open_shift(self) -> None:
        dialog = SecretPrompt("Open shift", [("opening_cash", "Opening cash (₹)")], self)
        dialog.inputs["opening_cash"].setEchoMode(QLineEdit.EchoMode.Normal)
        dialog.inputs["opening_cash"].setText("0.00")
        if dialog.exec() != dialog.DialogCode.Accepted:
            return
        try:
            paise = parse_rupees(dialog.values()["opening_cash"])
        except ValueError as error:
            QMessageBox.warning(self, "Invalid amount", str(error))
            return
        if self.host.perform(shift_service.open_shift, opening_cash_paise=paise):
            self.host.refresh_all()

    def _close_shift(self) -> None:
        _, own_shift, _ = self.host.call_service(operations_query_service.get_operational_status)
        if own_shift is None:
            return
        dialog = SecretPrompt(
            "Close your shift",
            [
                ("counted", "Counted cash (₹)"),
                ("difference_reason", "Reason if cash differs from expected"),
            ],
            self,
        )
        dialog.inputs["counted"].setEchoMode(QLineEdit.EchoMode.Normal)
        dialog.inputs["counted"].setText("0.00")
        dialog.inputs["difference_reason"].setEchoMode(QLineEdit.EchoMode.Normal)
        if dialog.exec() != dialog.DialogCode.Accepted:
            return
        try:
            amount = parse_rupees(dialog.values()["counted"])
        except ValueError as error:
            QMessageBox.warning(self, "Invalid amount", str(error))
            return
        if self.host.perform(
            shift_service.close_shift,
            shift_id=own_shift.id,
            counted_cash_paise=amount,
            cash_difference_reason=dialog.values().get("difference_reason") or None,
        ):
            self.host.refresh_all()

    def _open_bill(self, item) -> None:
        self.host.open_bill(item.data(Qt.ItemDataRole.UserRole))


class ReportsPage(QWidget):
    def __init__(self, host) -> None:
        super().__init__()
        self.host = host
        self.invoices: list[models.Invoice] = []
        layout = _page(
            "Sales & close reports",
            "Completed sales",
            "Invoice-time reporting in India Standard Time; every generated receipt is a sales receipt, not a tax invoice.",
        )
        self.setLayout(layout)
        filters = QHBoxLayout()
        today = datetime.now(timezone(timedelta(hours=5, minutes=30))).date()
        self.start_date = QDateEdit()
        self.start_date.setCalendarPopup(True)
        self.start_date.setDate(today)
        self.start_date.setAccessibleName("Report start date in India time")
        self.start_date.lineEdit().setAccessibleName("Report start date in India time")
        self.end_date = QDateEdit()
        self.end_date.setCalendarPopup(True)
        self.end_date.setDate(today)
        self.end_date.setAccessibleName("Report end date in India time")
        self.end_date.lineEdit().setAccessibleName("Report end date in India time")
        self.refresh_button = button("Refresh report", accent=True)
        self.export_button = button("Export CSV")
        filters.addWidget(QLabel("From"))
        filters.addWidget(self.start_date)
        filters.addWidget(QLabel("To"))
        filters.addWidget(self.end_date)
        filters.addWidget(self.refresh_button)
        filters.addWidget(self.export_button)
        filters.addStretch(1)
        layout.addLayout(filters)

        self.summary = QLabel("No report loaded")
        self.summary.setWordWrap(True)
        self.summary.setStyleSheet(
            f"background:#201e19;border:1px solid #524a3a;padding:10px;color:{PARCHMENT};font-size:13px;"
        )
        layout.addWidget(self.summary)

        self.tabs = QTabWidget()
        # Tab 1: Sales & Item Breakdown
        sales_tab = QWidget()
        sales_layout = QHBoxLayout(sales_tab)
        self.sale_table = QTableWidget(0, 4)
        self.sale_table.setHorizontalHeaderLabels(["Receipt", "Date / time", "Cashier", "Total"])
        self.sale_table.setAccessibleName("Completed sales in the selected date range")
        self.sale_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.sale_table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.sale_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.sale_table.itemSelectionChanged.connect(self._update_actions)
        sales_layout.addWidget(self.sale_table, 3)

        item_panel = panel(inset=True)
        item_layout = QVBoxLayout(item_panel)
        item_layout.addWidget(QLabel("ITEM SALES"))
        self.item_table = QTableWidget(0, 4)
        self.item_table.setHorizontalHeaderLabels(["Dish", "Qty", "Category", "Gross"])
        self.item_table.setAccessibleName("Item sales in selected date range")
        self.item_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        item_layout.addWidget(self.item_table, 2)
        item_layout.addWidget(QLabel("CATEGORY SALES"))
        self.category_table = QTableWidget(0, 2)
        self.category_table.setHorizontalHeaderLabels(["Category", "Gross"])
        self.category_table.setAccessibleName("Category sales in selected date range")
        self.category_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        item_layout.addWidget(self.category_table, 1)
        sales_layout.addWidget(item_panel, 2)
        self.tabs.addTab(sales_tab, "Sales & Items")

        # Tab 2: Cashier & Shift Performance
        perf_tab = QWidget()
        perf_layout = QHBoxLayout(perf_tab)
        cashier_box = panel(inset=True)
        cashier_layout = QVBoxLayout(cashier_box)
        cashier_layout.addWidget(QLabel("CASHIER PERFORMANCE"))
        self.cashier_table = QTableWidget(0, 3)
        self.cashier_table.setHorizontalHeaderLabels(["Staff", "Bills", "Total sales"])
        self.cashier_table.setAccessibleName("Cashier sales performance")
        self.cashier_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        cashier_layout.addWidget(self.cashier_table)
        perf_layout.addWidget(cashier_box, 1)

        shift_box = panel(inset=True)
        shift_layout = QVBoxLayout(shift_box)
        shift_layout.addWidget(QLabel("SHIFT PERFORMANCE"))
        self.shift_table = QTableWidget(0, 6)
        self.shift_table.setHorizontalHeaderLabels(
            ["Shift", "Cashier", "Sales", "Expected cash", "Counted cash", "Diff"]
        )
        self.shift_table.setAccessibleName("Shift performance and cash reconciliation")
        self.shift_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        shift_layout.addWidget(self.shift_table)
        perf_layout.addWidget(shift_box, 2)
        self.tabs.addTab(perf_tab, "Cashier & Shifts")

        # Tab 3: Refunds & Voids Audit
        corrections_tab = QWidget()
        corrections_layout = QHBoxLayout(corrections_tab)
        void_box = panel(inset=True)
        void_layout = QVBoxLayout(void_box)
        void_header = QHBoxLayout()
        void_header.addWidget(QLabel("VOID REQUESTS"))
        self.void_scope = QComboBox()
        self.void_scope.setAccessibleName("Void requests filter")
        self.void_scope.addItem("Pending only", True)
        self.void_scope.addItem("All void history", False)
        self.void_scope.currentIndexChanged.connect(self.refresh)
        void_header.addWidget(self.void_scope)
        void_layout.addLayout(void_header)
        self.request_list = QListWidget()
        self.request_list.setAccessibleName("Cancellation and void requests")
        self.request_list.currentRowChanged.connect(self._update_actions)
        void_layout.addWidget(self.request_list, 1)
        corrections_layout.addWidget(void_box, 1)

        refund_box = panel(inset=True)
        refund_layout = QVBoxLayout(refund_box)
        refund_layout.addWidget(QLabel("REFUND HISTORY"))
        self.refunds_table = QTableWidget(0, 6)
        self.refunds_table.setHorizontalHeaderLabels(
            ["Receipt", "Amount", "Method", "Staff", "Reason", "Time (IST)"]
        )
        self.refunds_table.setAccessibleName("Recorded refunds in selected date range")
        self.refunds_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        refund_layout.addWidget(self.refunds_table, 1)
        corrections_layout.addWidget(refund_box, 2)
        self.tabs.addTab(corrections_tab, "Refunds & Voids")

        layout.addWidget(self.tabs, 1)

        actions = QHBoxLayout()
        self.print_button = button("Preview sales receipt")
        self.refund_button = button("Record refund")
        self.void_request_button = button("Request void", danger=True)
        self.decide_void_button = button("Approve / reject void")
        for action in (
            self.print_button,
            self.refund_button,
            self.void_request_button,
            self.decide_void_button,
        ):
            actions.addWidget(action)
        layout.addLayout(actions)
        self.refresh_button.clicked.connect(self.refresh)
        self.export_button.clicked.connect(self.export_csv)
        self.print_button.clicked.connect(self.preview_receipt)
        self.refund_button.clicked.connect(self.record_refund)
        self.void_request_button.clicked.connect(self.request_void)
        self.decide_void_button.clicked.connect(self.decide_void)
        self._update_actions()

    def refresh(self) -> None:
        try:
            start = self.start_date.date().toPython()
            end = self.end_date.date().toPython()
            report = self.host.call_service(
                sales_report_service.get_sales_report,
                start_date=start,
                end_date=end,
            )
            self.invoices = self.host.call_service(
                sales_report_service.list_sales,
                start_date=start,
                end_date=end,
            )
            pending_only = bool(self.void_scope.currentData())
            requests = self.host.call_service(
                sales_report_service.list_cancellation_requests,
                pending_only=pending_only,
            )
            refunds = self.host.call_service(
                sales_report_service.list_refunds,
                start_date=start,
                end_date=end,
            )
        except Exception as error:
            self.host.show_error(error)
            return
        payments = report["payment_breakdown_paise"]
        self.summary.setText(
            f"Gross · {rupees(report['gross_sales_paise'])}    "
            f"Discounts · {rupees(report['discounts_paise'])}    "
            f"After discount · {rupees(report['sales_after_discount_paise'])}\n"
            f"Refunds · {rupees(report['refunds_paise'])}    "
            f"Net sales · {rupees(report['net_sales_paise'])}    "
            f"Completed · {report['completed_bill_count']}    "
            f"Average · {rupees(int(report['average_bill_paise']))}\n"
            f"Cash · {rupees(payments['cash'])}    UPI · {rupees(payments['upi'])}    "
            f"Card · {rupees(payments['card'])}    Voids · {report['cancelled_bill_count']}"
        )
        self.sale_table.setRowCount(len(self.invoices))
        for row, invoice in enumerate(self.invoices):
            values = (
                invoice.invoice_number,
                invoice.finalized_at.astimezone(timezone(timedelta(hours=5, minutes=30))).strftime(
                    "%d %b %Y %I:%M %p"
                ),
                invoice.finalizer.name,
                rupees(invoice.final_total_paise),
            )
            for column, value in enumerate(values):
                cell = QTableWidgetItem(value)
                if column == 0:
                    cell.setData(Qt.ItemDataRole.UserRole, invoice.id)
                self.sale_table.setItem(row, column, cell)
        self.sale_table.resizeColumnsToContents()

        self.item_table.setRowCount(len(report["item_sales"]))
        for row, item in enumerate(report["item_sales"]):
            for column, value in enumerate(
                (
                    f"{item['product_code']} · {item['product_name']}",
                    str(item["quantity"]),
                    item["category_name"],
                    rupees(item["gross_paise"]),
                )
            ):
                self.item_table.setItem(row, column, QTableWidgetItem(value))
        self.item_table.resizeColumnsToContents()

        categories = report["category_sales"]
        self.category_table.setRowCount(len(categories))
        for row, cat in enumerate(categories):
            self.category_table.setItem(row, 0, QTableWidgetItem(cat["category_name"]))
            self.category_table.setItem(row, 1, QTableWidgetItem(rupees(cat["gross_paise"])))
        self.category_table.resizeColumnsToContents()

        cashiers = report["cashier_performance"]
        self.cashier_table.setRowCount(len(cashiers))
        for row, entry in enumerate(cashiers):
            self.cashier_table.setItem(row, 0, QTableWidgetItem(entry["name"]))
            self.cashier_table.setItem(row, 1, QTableWidgetItem(str(entry["bill_count"])))
            self.cashier_table.setItem(row, 2, QTableWidgetItem(rupees(entry["total_paise"])))
        self.cashier_table.resizeColumnsToContents()

        shifts = report["shift_performance"]
        self.shift_table.setRowCount(len(shifts))
        for row, entry in enumerate(shifts):
            values = (
                f"#{entry['shift_id']}",
                entry["cashier"],
                rupees(entry["sales_paise"]),
                rupees(entry["expected_cash_paise"])
                if entry["expected_cash_paise"] is not None
                else "—",
                rupees(entry["counted_cash_paise"])
                if entry["counted_cash_paise"] is not None
                else "—",
                rupees(abs(entry["cash_difference_paise"]))
                if entry["cash_difference_paise"] is not None
                else "—",
            )
            for col, value in enumerate(values):
                self.shift_table.setItem(row, col, QTableWidgetItem(value))
        self.shift_table.resizeColumnsToContents()

        self.request_list.clear()
        for request in requests:
            item = QListWidgetItem(
                f"[{request.status.upper()}] {request.invoice.invoice_number} · {request.reason}"
            )
            item.setData(Qt.ItemDataRole.UserRole, request.id)
            item.setData(Qt.ItemDataRole.UserRole + 1, request.status)
            self.request_list.addItem(item)

        self.refunds_table.setRowCount(len(refunds))
        for row, entry in enumerate(refunds):
            values = (
                entry["invoice_number"],
                rupees(entry["amount_paise"]),
                entry["method"].upper(),
                entry["actor_name"],
                entry["reason"],
                entry["created_at"]
                .astimezone(timezone(timedelta(hours=5, minutes=30)))
                .strftime("%d %b %I:%M %p"),
            )
            for col, value in enumerate(values):
                self.refunds_table.setItem(row, col, QTableWidgetItem(value))
        self.refunds_table.resizeColumnsToContents()
        self._update_actions()

    def _selected_invoice(self) -> models.Invoice | None:
        row = self.sale_table.currentRow()
        return self.invoices[row] if 0 <= row < len(self.invoices) else None

    def _selected_request_id(self) -> int | None:
        item = self.request_list.currentItem()
        if item is None or item.data(Qt.ItemDataRole.UserRole + 1) != "pending":
            return None
        return item.data(Qt.ItemDataRole.UserRole)

    def _update_actions(self, *_args) -> None:
        selected = self._selected_invoice()
        self.print_button.setEnabled(selected is not None and self.host.can_reprint_bill)
        self.refund_button.setEnabled(
            selected is not None and "refund.record" in self.host._permissions
        )
        self.void_request_button.setEnabled(
            selected is not None and "cancellation.request" in self.host._permissions
        )
        self.decide_void_button.setEnabled(
            self._selected_request_id() is not None
            and "cancellation.approve" in self.host._permissions
        )

    def export_csv(self) -> None:
        destination, _ = QFileDialog.getSaveFileName(
            self, "Export sales report", "thonmarabu-sales.csv", "CSV file (*.csv)"
        )
        if not destination:
            return
        try:
            path = self.host.call_service(
                sales_report_service.export_sales_csv,
                start_date=self.start_date.date().toPython(),
                end_date=self.end_date.date().toPython(),
                destination=Path(destination),
            )
        except Exception as error:
            self.host.show_error(error)
            return
        QMessageBox.information(self, "Export complete", f"Sales report saved to:\n{path}")

    def request_void(self) -> None:
        invoice = self._selected_invoice()
        if invoice is None:
            return
        if prompt_request_void(self, self.host, invoice):
            self.host.refresh_all()

    def decide_void(self) -> None:
        request_id = self._selected_request_id()
        if request_id is None:
            return
        answer = QMessageBox.question(
            self,
            "Decide void request",
            "Approve the full void and refund its original payment split? Choose No to reject.",
            QMessageBox.StandardButton.Yes
            | QMessageBox.StandardButton.No
            | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if answer == QMessageBox.StandardButton.Cancel:
            return
        prompt = ReasonPrompt("Void decision", "Reason for approval or rejection", self)
        if prompt.exec() != prompt.DialogCode.Accepted:
            return
        if self.host.perform(
            refund_service.decide_cancellation,
            request_id=request_id,
            approve=answer == QMessageBox.StandardButton.Yes,
            reason=prompt.reason(),
        ):
            self.host.refresh_all()

    def record_refund(self) -> None:
        invoice = self._selected_invoice()
        if invoice is None:
            return
        if prompt_record_refund(self, self.host, invoice):
            self.host.refresh_all()

    def preview_receipt(self) -> None:
        invoice = self._selected_invoice()
        if invoice is None:
            return
        try:
            printer_settings = load_printer_settings()
            preview_receipt = self.host.call_service(
                receipt_service.preview_invoice_print,
                invoice_id=invoice.id,
            )
        except Exception as error:
            self.host.show_error(error)
            return
        show_receipt_preview(
            self,
            preview_receipt,
            title="Sales receipt preview",
            accessible_name="Completed sales receipt preview",
            settings=printer_settings,
        )

class PosPage(QWidget):
    def __init__(self, host) -> None:
        super().__init__()
        self.host = host
        self.current_bill: models.Bill | None = None
        self.products: list[models.Product] = []
        self._last_product_cols = 2
        layout = _page(
            "Point of sale",
            "Front counter",
            "Touch-ready product selection with a live draft panel.",
        )
        self.setLayout(layout)

        self.body = QSplitter(Qt.Orientation.Horizontal)
        catalog = panel()
        catalog_layout = QVBoxLayout(catalog)
        filters = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search dish code or name")
        self.search.setAccessibleName("Search dishes by code or name")
        self.search.textChanged.connect(self.refresh_products)
        self.category = QComboBox()
        self.category.setAccessibleName("Filter by category")
        self.category.currentIndexChanged.connect(self.refresh_products)
        filters.addWidget(self.search, 2)
        filters.addWidget(self.category, 1)
        catalog_layout.addLayout(filters)
        self.products_scroll = QScrollArea()
        self.products_scroll.setWidgetResizable(True)
        self.products_container = QWidget()
        self.products_grid = QGridLayout(self.products_container)
        self.products_grid.setContentsMargins(3, 3, 3, 3)
        self.products_grid.setSpacing(9)
        self.products_scroll.setWidget(self.products_container)
        catalog_layout.addWidget(self.products_scroll)
        self.body.addWidget(catalog)

        bill_panel = panel()
        bill_layout = QVBoxLayout(bill_panel)
        bill_layout.setContentsMargins(14, 14, 14, 14)
        title_row = QHBoxLayout()
        title_row.addWidget(QLabel("CURRENT BILL"))
        self.bill_status = QLabel("No draft selected")
        self.bill_status.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.bill_status.setObjectName("muted")
        title_row.addWidget(self.bill_status)
        bill_layout.addLayout(title_row)
        type_actions = QHBoxLayout()
        self.new_counter = button("New counter", accent=True)
        self.new_takeaway = button("New takeaway")
        self.new_counter.clicked.connect(lambda: self.create_bill("counter"))
        self.new_takeaway.clicked.connect(lambda: self.create_bill("takeaway"))
        type_actions.addWidget(self.new_counter)
        type_actions.addWidget(self.new_takeaway)
        bill_layout.addLayout(type_actions)

        self.bill_items_scroll = QScrollArea()
        self.bill_items_scroll.setWidgetResizable(True)
        bill_items_container = QWidget()
        self.bill_items = QVBoxLayout(bill_items_container)
        self.bill_items.setContentsMargins(0, 0, 4, 0)
        self.bill_items.setSpacing(6)
        self.bill_items.addStretch(1)
        self.bill_items_scroll.setWidget(bill_items_container)
        bill_layout.addWidget(self.bill_items_scroll, 1)

        self.discount_label = QLabel("Discount · —")
        bill_layout.addWidget(self.discount_label)
        self.subtotal_label = QLabel("Subtotal · ₹0.00")
        bill_layout.addWidget(self.subtotal_label)
        self.total_label = QLabel("₹0.00")
        self.total_label.setAccessibleName("Final draft total")
        self.total_label.setStyleSheet(f"font-size:30px;font-weight:800;color:{BRASS};")
        bill_layout.addWidget(self.total_label)
        tax = QLabel("NOT A TAX INVOICE · Draft bill only")
        tax.setAlignment(Qt.AlignmentFlag.AlignCenter)
        tax.setStyleSheet("color:#d1b878;font-weight:700;letter-spacing:1px;")
        tax.setAccessibleName("Not a tax invoice notice")
        bill_layout.addWidget(tax)
        actions = QGridLayout()
        self.discount_button = button("Discount")
        self.clear_discount_button = button("Clear discount")
        self.hold_button = button("Hold bill", positive=True)
        self.resume_button = button("Resume held")
        self.discard_button = button("Discard draft", danger=True)
        self.reprice_button = button("Reprice held line")
        self.print_receipt_button = button("Preview draft receipt")
        self.complete_button = button("Complete sale", positive=True)
        self.discount_button.clicked.connect(self.apply_discount)
        self.clear_discount_button.clicked.connect(self.clear_discount)
        self.hold_button.clicked.connect(self.hold_bill)
        self.resume_button.clicked.connect(lambda: self.host.show_page("held"))
        self.discard_button.clicked.connect(self.discard_bill)
        self.reprice_button.clicked.connect(self.reprice_line)
        self.print_receipt_button.clicked.connect(self.preview_receipt)
        self.complete_button.clicked.connect(self.complete_sale)
        for row, widget in enumerate(
            (
                self.discount_button,
                self.clear_discount_button,
                self.hold_button,
                self.resume_button,
                self.discard_button,
                self.reprice_button,
                self.print_receipt_button,
                self.complete_button,
            )
        ):
            actions.addWidget(widget, row // 2, row % 2)
        bill_layout.addLayout(actions)
        self.body.addWidget(bill_panel)
        self.body.setStretchFactor(0, 7)
        self.body.setStretchFactor(1, 5)
        layout.addWidget(self.body, 1)

        QShortcut(QKeySequence("Ctrl+F"), self, activated=self.search.setFocus)
        QShortcut(QKeySequence("F9"), self, activated=self.hold_bill)
        self.setObjectName("posPage")

    def _product_columns(self) -> int:
        viewport_width = self.products_scroll.viewport().width() if hasattr(self, "products_scroll") else 600
        if viewport_width >= 760:
            return 3
        if viewport_width >= 430:
            return 2
        return 1

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if hasattr(self, "body"):
            self.body.setOrientation(
                Qt.Orientation.Vertical if self.width() < 860 else Qt.Orientation.Horizontal
            )
        cols = self._product_columns()
        if cols != self._last_product_cols and self.products:
            self._last_product_cols = cols
            self.refresh_products()

    def refresh(self) -> None:
        categories = self.host.call_service(category_service.list_categories)
        selected = self.category.currentData()
        self.category.blockSignals(True)
        self.category.clear()
        self.category.addItem("All categories", None)
        for category in categories:
            self.category.addItem(category.name, category.id)
        if selected is not None:
            index = self.category.findData(selected)
            if index >= 0:
                self.category.setCurrentIndex(index)
        self.category.blockSignals(False)
        self.refresh_products()
        if self.host.current_bill_id is None:
            self.current_bill = None
            self._render_bill()
        else:
            try:
                self.current_bill = self.host.call_service(
                    billing_service.get_bill, bill_id=self.host.current_bill_id
                )
                if (
                    self.current_bill.invoice is not None
                    or self.current_bill.status not in {"draft", "held"}
                ):
                    self.current_bill = None
                    self.host.current_bill_id = None
            except Exception:
                self.current_bill = None
        self._render_bill()

    def refresh_products(self, _change=None) -> None:
        if not hasattr(self, "products_grid"):
            return
        category_id = self.category.currentData() if self.category.count() else None
        self.products = self.host.call_service(
            product_service.search_products,
            query=self.search.text(),
            category_id=category_id,
            active_only=True,
            include_unavailable=False,
        )
        while self.products_grid.count():
            item = self.products_grid.takeAt(0)
            if item.widget():
                item.widget().hide()
                item.widget().deleteLater()
        if not self.products:
            empty = QLabel("No available dishes match this search.")
            empty.setObjectName("muted")
            self.products_grid.addWidget(empty, 0, 0)
            return
        columns = self._product_columns()
        self._last_product_cols = columns
        for index, product in enumerate(self.products):
            tile = QPushButton()
            tile.setObjectName(f"product-{product.id}")
            tile.setAccessibleName(f"Add {product.name_en}, {rupees(product.current_price_paise)}")
            tile.setMinimumHeight(104)
            tile.setStyleSheet(
                "QPushButton { text-align:left; padding:8px; background:#302b22; border:1px solid #524a3a; }"
                "QPushButton:hover { background:#3b3428; border-color:#c4a15d; }"
            )
            item_layout = QHBoxLayout(tile)
            glyph = FoodGlyph()
            item_layout.addWidget(glyph)
            text_box = QVBoxLayout()
            name = QLabel(product.name_en)
            name.setWordWrap(True)
            name.setStyleSheet("font-size:14px;font-weight:700;")
            code = QLabel(product.product_code)
            code.setObjectName("muted")
            price = QLabel(rupees(product.current_price_paise))
            price.setStyleSheet(f"color:{BRASS};font-size:16px;font-weight:800;")
            text_box.addWidget(name)
            text_box.addWidget(code)
            text_box.addStretch(1)
            text_box.addWidget(price)
            item_layout.addLayout(text_box, 1)
            tile.clicked.connect(lambda _checked=False, pid=product.id: self.add_product(pid))
            self.products_grid.addWidget(tile, index // columns, index % columns)

    def create_bill(self, bill_type: str) -> None:
        try:
            bill_id = self.host.call_service(
                billing_service.create_bill,
                client_request_uuid=uuid4(),
                bill_type=bill_type,
            )
            self.host.current_bill_id = bill_id
            self.refresh()
        except Exception as error:
            self.host.show_error(error)

    def add_product(self, product_id: int) -> None:
        if self.current_bill is None:
            self.create_bill("counter")
            if self.current_bill is None:
                return
        if self.current_bill.status != "draft":
            QMessageBox.information(self, "Held bill", "Resume this bill before adding dishes.")
            return
        if self.host.perform(
            billing_service.add_item,
            bill_id=self.current_bill.id,
            expected_version=self.current_bill.version,
            product_id=product_id,
            quantity=1,
        ):
            self.refresh()

    def _clear_lines(self) -> None:
        while self.bill_items.count():
            item = self.bill_items.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

    def _render_bill(self) -> None:
        self._clear_lines()
        bill = self.current_bill
        if bill is None:
            self.bill_items.addStretch(1)
            self.bill_status.setText("No draft selected")
            self.subtotal_label.setText("Subtotal · ₹0.00")
            self.discount_label.setText("Discount · —")
            self.total_label.setText("₹0.00")
            for button_widget in (
                self.discount_button,
                self.clear_discount_button,
                self.hold_button,
                self.discard_button,
                self.reprice_button,
                self.print_receipt_button,
                self.complete_button,
            ):
                button_widget.setEnabled(False)
            return
        self.bill_status.setText(
            f"{bill.bill_type.title()} · {bill.status.title()} · v{bill.version}"
        )
        for line in bill.items:
            row = QWidget()
            row_layout = QHBoxLayout(row)
            row_layout.setContentsMargins(2, 3, 2, 3)
            detail = QVBoxLayout()
            name = QLabel(line.product_name_snapshot)
            name.setWordWrap(True)
            detail.addWidget(name)
            suffix = f"{line.product_code_snapshot} · {rupees(line.unit_price_paise)} ea"
            unavailable = not (
                line.product.is_active
                and line.product.is_available
                and line.product.category.is_active
            )
            if unavailable:
                suffix += " · UNAVAILABLE — REMOVE BEFORE FINALISATION"
            sub = QLabel(suffix)
            sub.setStyleSheet("color:#d1b878;" if unavailable else f"color:{MUTED};")
            sub.setWordWrap(True)
            detail.addWidget(sub)
            row_layout.addLayout(detail, 2)
            qty = QLabel(str(line.quantity))
            qty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            qty.setMinimumWidth(28)
            minus = button("−")
            minus.setAccessibleName(f"Decrease {line.product_name_snapshot} quantity")
            minus.setMinimumWidth(42)
            plus = button("+")
            plus.setAccessibleName(f"Increase {line.product_name_snapshot} quantity")
            plus.setMinimumWidth(42)
            remove = button("Remove", danger=True)
            remove.setAccessibleName(f"Remove {line.product_name_snapshot}")
            minus.setEnabled(bill.status == "draft" and line.quantity > 1)
            plus.setEnabled(bill.status == "draft")
            remove.setEnabled(bill.status == "draft")
            minus.clicked.connect(
                lambda _=False, entry=line: self._change_quantity(entry, entry.quantity - 1)
            )
            plus.clicked.connect(
                lambda _=False, entry=line: self._change_quantity(entry, entry.quantity + 1)
            )
            remove.clicked.connect(lambda _=False, entry=line: self._remove_item(entry))
            row_layout.addWidget(minus)
            row_layout.addWidget(qty)
            row_layout.addWidget(plus)
            row_layout.addWidget(remove)
            self.bill_items.addWidget(row)
        self.bill_items.addStretch(1)
        self.subtotal_label.setText(f"Subtotal · {rupees(bill.subtotal_paise)}")
        self.discount_label.setText(
            f"Discount · {rupees(bill.discount_paise)}"
            + (f" · {bill.discount_reason}" if bill.discount_reason else " · none")
        )
        self.total_label.setText(rupees(bill.final_total_paise))
        is_draft = bill.status == "draft"
        is_held = bill.status == "held"
        self.discount_button.setEnabled(is_draft)
        self.clear_discount_button.setEnabled(is_draft and bill.discount_paise > 0)
        self.hold_button.setEnabled(is_draft)
        self.discard_button.setEnabled(is_draft or is_held)
        self.reprice_button.setEnabled(is_held and self.host.is_owner and bool(bill.items))
        self.print_receipt_button.setEnabled(
            (is_draft or is_held) and self.host.can_reprint_bill
        )
        self.complete_button.setEnabled(is_draft and bool(bill.items))

    def complete_sale(self) -> None:
        bill = self.current_bill
        if bill is None or bill.status != "draft":
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("Complete sale and record payment")
        fit_dialog_to_screen(dialog, 520, 480)
        outer = QVBoxLayout(dialog)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        body = QWidget()
        layout = QVBoxLayout(body)
        summary_label = QLabel(
            f"Final total: <b>{rupees(bill.final_total_paise)}</b><br>"
            "Split the exact amount across cash, UPI and card. UPI/card entries "
            "require the cashier to confirm the payment manually."
        )
        summary_label.setWordWrap(True)
        layout.addWidget(summary_label)
        controls = QGridLayout()
        method = QComboBox()
        method.setAccessibleName("Payment method")
        method.addItems(["Cash", "UPI", "Card"])
        amount = _money_input(rupees_input(bill.final_total_paise))
        tendered = _money_input(rupees_input(bill.final_total_paise))
        tendered.setAccessibleName("Cash tendered in rupees")
        reference = QLineEdit()
        reference.setAccessibleName("Payment reference")
        reference.setPlaceholderText("Optional transaction reference")
        confirmed = QCheckBox("I manually confirmed this UPI/card payment")
        controls.addWidget(QLabel("Method"), 0, 0)
        controls.addWidget(method, 0, 1)
        controls.addWidget(QLabel("Applied amount (₹)"), 1, 0)
        controls.addWidget(amount, 1, 1)
        controls.addWidget(QLabel("Cash tendered (₹)"), 2, 0)
        controls.addWidget(tendered, 2, 1)
        controls.addWidget(QLabel("Reference"), 3, 0)
        controls.addWidget(reference, 3, 1)
        controls.addWidget(confirmed, 4, 0, 1, 2)
        layout.addLayout(controls)

        def sync_method_fields() -> None:
            is_cash = method.currentText().lower() == "cash"
            tendered.setEnabled(is_cash)
            confirmed.setEnabled(not is_cash)
            if is_cash:
                confirmed.setChecked(False)

        method.currentIndexChanged.connect(sync_method_fields)
        sync_method_fields()

        table = QTableWidget(0, 4)
        table.setHorizontalHeaderLabels(["Method", "Applied", "Tendered", "Change"])
        table.setAccessibleName("Payment split for this sale")
        table.setMinimumHeight(100)
        layout.addWidget(table, 1)
        balance = QLabel()
        layout.addWidget(balance)
        entries: list[dict] = []
        scroll.setWidget(body)
        outer.addWidget(scroll, 1)

        finalized = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Cancel | QDialogButtonBox.StandardButton.Ok
        )
        finalized.button(QDialogButtonBox.StandardButton.Ok).setText("Complete sale")
        finalized.button(QDialogButtonBox.StandardButton.Ok).setEnabled(False)
        outer.addWidget(finalized)

        def refresh_payments() -> None:
            paid = sum(row["amount_paise"] for row in entries)
            remaining = bill.final_total_paise - paid
            balance.setText(f"Remaining to pay · {rupees(max(0, remaining))}")
            table.setRowCount(len(entries))
            for index, row in enumerate(entries):
                table.setItem(index, 0, QTableWidgetItem(row["method"].upper()))
                table.setItem(index, 1, QTableWidgetItem(rupees(row["amount_paise"])))
                table.setItem(
                    index,
                    2,
                    QTableWidgetItem(
                        "—" if row.get("tendered_paise") is None else rupees(row["tendered_paise"])
                    ),
                )
                change_paise = (
                    row["tendered_paise"] - row["amount_paise"]
                    if row.get("tendered_paise") is not None
                    else 0
                )
                table.setItem(index, 3, QTableWidgetItem(rupees(change_paise)))
            finalized.button(QDialogButtonBox.StandardButton.Ok).setEnabled(
                paid == bill.final_total_paise
            )

        def add_payment() -> None:
            try:
                amount_paise = parse_rupees(amount.text(), allow_zero=False)
                already_paid = sum(row["amount_paise"] for row in entries)
                if amount_paise <= 0 or already_paid + amount_paise > bill.final_total_paise:
                    raise ValueError("Payment amount must be positive and cannot exceed the remaining total.")
                method_key = method.currentText().lower()
                row = {
                    "method": method_key,
                    "amount_paise": amount_paise,
                    "reference": reference.text().strip() or None,
                }
                if method_key == "cash":
                    tendered_paise = parse_rupees(tendered.text())
                    if tendered_paise < amount_paise:
                        raise ValueError("Cash tendered must be at least the applied cash amount.")
                    row["tendered_paise"] = tendered_paise
                else:
                    if not confirmed.isChecked():
                        raise ValueError("Confirm the UPI/card payment manually before adding it.")
                    row["manual_confirmation"] = True
                entries.append(row)
                remaining_paise = max(0, bill.final_total_paise - already_paid - amount_paise)
                amount.setText(rupees_input(remaining_paise))
                tendered.setText(rupees_input(remaining_paise))
                reference.clear()
                confirmed.setChecked(False)
                refresh_payments()
            except ValueError as error:
                QMessageBox.warning(dialog, "Payment needs attention", str(error))

        add = button("Add payment", accent=True)
        remove = button("Remove selected")
        add.clicked.connect(add_payment)

        def remove_payment() -> None:
            row = table.currentRow()
            if row >= 0:
                entries.pop(row)
                paid = sum(item["amount_paise"] for item in entries)
                remaining_paise = max(0, bill.final_total_paise - paid)
                amount.setText(rupees_input(remaining_paise))
                tendered.setText(rupees_input(remaining_paise))
                refresh_payments()

        remove.clicked.connect(remove_payment)
        row_actions = QHBoxLayout()
        row_actions.addWidget(add)
        row_actions.addWidget(remove)
        layout.insertLayout(2, row_actions)
        request_key = str(uuid4())

        def finish_sale(button_clicked) -> None:
            if finalized.standardButton(button_clicked) == QDialogButtonBox.StandardButton.Cancel:
                dialog.reject()
                return
            try:
                invoice_id = self.host.call_service(
                    sales_service.finalize_bill,
                    bill_id=bill.id,
                    expected_version=bill.version,
                    idempotency_key=request_key,
                    payments=list(entries),
                )
                invoice = self.host.call_service(
                    sales_report_service.get_invoice,
                    invoice_id=invoice_id,
                )
            except Exception as error:
                self.host.show_error(error)
                return
            dialog.accept()
            self.host.current_bill_id = None
            self.host.refresh_all()
            answer = QMessageBox.question(
                self,
                "Sale completed",
                f"Sale {invoice.invoice_number} is complete.\n\n"
                "SALES RECEIPT — NOT A TAX INVOICE\n\n"
                "Preview the generated sales receipt on screen now?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.Yes,
            )
            if answer == QMessageBox.StandardButton.Yes:
                try:
                    printer_settings = load_printer_settings()
                    receipt = self.host.call_service(
                        receipt_service.preview_invoice_print,
                        invoice_id=invoice.id,
                    )
                    show_receipt_preview(
                        self,
                        receipt,
                        title="Sales receipt preview",
                        accessible_name="Completed sales receipt preview",
                        settings=printer_settings,
                    )
                except Exception as error:
                    self.host.show_error(error)

        finalized.clicked.connect(finish_sale)
        refresh_payments()
        dialog.exec()

    def preview_receipt(self) -> None:
        bill = self.current_bill
        if bill is None or bill.status not in {"draft", "held"}:
            return
        try:
            printer_settings = load_printer_settings()
        except ValueError as error:
            self.host.show_error(error)
            return
        cross_cashier = self.host.current_user.id not in {
            bill.created_by_user_id,
            bill.current_operator_user_id,
        }
        reason = None
        if cross_cashier:
            prompt = ReasonPrompt(
                "Preview another cashier's held bill",
                "Reason for accessing this held draft",
                self,
            )
            if prompt.exec() != prompt.DialogCode.Accepted:
                return
            reason = prompt.reason()

        try:
            preview_receipt = self.host.call_service(
                receipt_service.preview_draft_print,
                bill_id=bill.id,
                expected_version=bill.version,
                reason=reason,
            )
        except Exception as error:
            self.host.show_error(error)
            return

        show_receipt_preview(
            self,
            preview_receipt,
            title="Draft receipt preview",
            accessible_name="Draft receipt preview",
            settings=printer_settings,
        )

    def _change_quantity(self, item, quantity: int) -> None:
        if self.current_bill is None:
            return
        if self.host.perform(
            billing_service.update_item_quantity,
            bill_id=self.current_bill.id,
            item_id=item.id,
            expected_version=self.current_bill.version,
            quantity=quantity,
        ):
            self.refresh()

    def _remove_item(self, item) -> None:
        if self.current_bill is None:
            return
        if self.host.perform(
            billing_service.remove_item,
            bill_id=self.current_bill.id,
            item_id=item.id,
            expected_version=self.current_bill.version,
        ):
            self.refresh()

    def apply_discount(self) -> None:
        bill = self.current_bill
        if bill is None:
            return
        dialog = DiscountDialog(self)
        if dialog.exec() != dialog.DialogCode.Accepted:
            return
        try:
            kind, value, reason = dialog.values()
        except ValueError as error:
            self.host.show_error(error)
            return
        args = {
            "bill_id": bill.id,
            "expected_version": bill.version,
            "discount_type": kind,
            "discount_value": value,
            "reason": reason,
        }
        try:
            self.host.call_service(billing_service.set_discount, **args)
            self.refresh()
            return
        except DiscountApprovalRequiredError:
            pass
        except Exception as error:
            self.host.show_error(error)
            return

        credentials = SecretPrompt(
            "Higher-role approval",
            [("user_code", "Approver staff code"), ("password", "Approver password")],
            self,
        )
        credentials.inputs["user_code"].setEchoMode(QLineEdit.EchoMode.Normal)
        credentials.inputs["password"].setEchoMode(QLineEdit.EchoMode.Password)
        if credentials.exec() != credentials.DialogCode.Accepted:
            return
        try:
            with self.host.session_factory() as session:
                approver_session = auth_service.login(
                    session,
                    user_code=credentials.values()["user_code"].strip(),
                    password=credentials.values()["password"],
                )
            pin_dialog = SecretPrompt("Approval PIN", [("pin", "Approver's 6-digit PIN")], self)
            pin_dialog.inputs["pin"].setMaxLength(6)
            if pin_dialog.exec() != pin_dialog.DialogCode.Accepted:
                self.host.logout_session(approver_session)
                return
            self.host.call_service(
                billing_service.set_discount,
                **args,
                approver_session=approver_session,
                approver_pin=pin_dialog.values()["pin"],
            )
            self.refresh()
        except Exception as error:
            self.host.show_error(error)
        finally:
            if "approver_session" in locals():
                self.host.logout_session(approver_session)

    def clear_discount(self) -> None:
        if self.current_bill is None:
            return
        dialog = ReasonPrompt("Clear discount", "Reason for clearing this discount", self)
        if dialog.exec() != dialog.DialogCode.Accepted:
            return
        if self.host.perform(
            billing_service.clear_discount,
            bill_id=self.current_bill.id,
            expected_version=self.current_bill.version,
            reason=dialog.reason(),
        ):
            self.refresh()

    def hold_bill(self) -> None:
        if self.current_bill is None:
            return
        dialog = ReasonPrompt("Hold this bill", "Reason for holding", self)
        if dialog.exec() != dialog.DialogCode.Accepted:
            return
        if self.host.perform(
            billing_service.hold_bill,
            bill_id=self.current_bill.id,
            expected_version=self.current_bill.version,
            reason=dialog.reason(),
        ):
            self.refresh()

    def discard_bill(self) -> None:
        if self.current_bill is None:
            return
        if not confirm_action(
            self, "Discard bill", "This draft will be marked discarded and retained in history."
        ):
            return
        dialog = ReasonPrompt("Discard bill", "Reason for discarding this draft", self)
        if dialog.exec() != dialog.DialogCode.Accepted:
            return
        if self.host.perform(
            billing_service.discard_bill,
            bill_id=self.current_bill.id,
            expected_version=self.current_bill.version,
            reason=dialog.reason(),
        ):
            self.host.current_bill_id = None
            self.refresh()

    def reprice_line(self) -> None:
        if self.current_bill is None or not self.current_bill.items:
            return
        labels = [
            f"{line.product_name_snapshot} · current {rupees(line.unit_price_paise)}"
            for line in self.current_bill.items
        ]
        choice, ok = QInputDialogCompat.choose(self, "Reprice held bill line", labels)
        if not ok:
            return
        line = self.current_bill.items[labels.index(choice)]
        dialog = SecretPrompt(
            "Reprice held bill", [("price", "New unit price (₹)"), ("reason", "Reason")], self
        )
        dialog.inputs["price"].setEchoMode(QLineEdit.EchoMode.Normal)
        if dialog.exec() != dialog.DialogCode.Accepted:
            return
        try:
            price = parse_rupees(dialog.values()["price"])
        except ValueError as error:
            self.host.show_error(error)
            return
        reason = dialog.values()["reason"].strip()
        if not reason:
            self.host.show_error(ValueError("A reason is required."))
            return
        if self.host.perform(
            billing_service.reprice_held_bill_item,
            bill_id=self.current_bill.id,
            item_id=line.id,
            expected_version=self.current_bill.version,
            new_unit_price_paise=price,
            reason=reason,
        ):
            self.refresh()


class QInputDialogCompat:
    @staticmethod
    def choose(parent: QWidget, title: str, items: list[str]) -> tuple[str, bool]:
        from PySide6.QtWidgets import QInputDialog

        return QInputDialog.getItem(parent, title, "Select a line", items, 0, False)


class DiscountDialog(QDialog):
    """Private, self-contained discount form used by the POS panel."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Apply a discount")
        self.setMinimumWidth(420)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 22)
        layout.addWidget(heading("Apply a discount", "Reason required"))
        self.kind = QComboBox()
        self.kind.addItem("Percentage", "percentage")
        self.kind.addItem("Fixed amount", "fixed")
        self.value = QLineEdit()
        self.value.setAccessibleName("Discount percentage or rupee amount")
        self.reason = QPlainTextEdit()
        self.reason.setAccessibleName("Discount reason")
        self.reason.setPlaceholderText("Enter a reason for this discount")
        self.reason.setMaximumHeight(84)
        form = QFormLayout()
        form.addRow("Discount type", self.kind)
        form.addRow("Value", self.value)
        form.addRow("Reason", self.reason)
        layout.addLayout(form)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Cancel | QDialogButtonBox.StandardButton.Ok
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def values(self):
        reason = self.reason.toPlainText().strip()
        if not reason:
            raise ValueError("Enter a reason for the discount.")
        kind = self.kind.currentData()
        try:
            amount = Decimal(self.value.text().strip())
        except InvalidOperation as error:
            raise ValueError("Enter a valid discount value.") from error
        if not amount.is_finite() or amount <= 0:
            raise ValueError("Discount value must be positive.")
        if kind == "percentage":
            scaled = amount * 100
            if scaled != scaled.to_integral_value():
                raise ValueError("Percentage supports at most two decimal places.")
            value = int(scaled)
        else:
            value = parse_rupees(self.value.text(), allow_zero=False)
        return kind, value, reason


class HeldBillsPage(QWidget):
    def __init__(self, host) -> None:
        super().__init__()
        self.host = host
        self.own_bills = []
        self.other_bills = []
        layout = _page(
            "Held bills",
            "The waiting rail",
            "Resume work without losing its original item and price snapshots.",
        )
        self.setLayout(layout)
        self.split = QSplitter(Qt.Orientation.Horizontal)
        own = panel()
        own_layout = QVBoxLayout(own)
        own_header = QHBoxLayout()
        own_header.addWidget(QLabel("YOUR DRAFTS AND HELD BILLS"))
        self.refresh_button = button("Refresh")
        self.refresh_button.clicked.connect(self.refresh)
        own_header.addStretch(1)
        own_header.addWidget(self.refresh_button)
        own_layout.addLayout(own_header)
        notice = QLabel("NOT A TAX INVOICE · Draft and held bills only")
        notice.setStyleSheet("color:#d1b878;font-weight:700;letter-spacing:1px;")
        notice.setAccessibleName("Not a tax invoice notice")
        own_layout.addWidget(notice)
        self.own_table = self._table()
        own_layout.addWidget(self.own_table)
        own_actions = QHBoxLayout()
        self.resume_own = button("Resume selected", accent=True)
        self.discard_own = button("Discard selected", danger=True)
        self.resume_own.clicked.connect(lambda: self._resume(False))
        self.discard_own.clicked.connect(lambda: self._discard(False))
        own_actions.addWidget(self.resume_own)
        own_actions.addWidget(self.discard_own)
        own_layout.addLayout(own_actions)
        self.split.addWidget(own)

        other = panel()
        other_layout = QVBoxLayout(other)
        other_layout.addWidget(QLabel("TEAM HELD BILLS"))
        self.other_table = self._table()
        other_layout.addWidget(self.other_table)
        self.load_other = button("View other held bills")
        self.load_other.clicked.connect(self._load_other)
        self.resume_other = button("Resume selected", accent=True)
        self.resume_other.clicked.connect(lambda: self._resume(True))
        other_layout.addWidget(self.load_other)
        other_layout.addWidget(self.resume_other)
        self.reprice_button = button("Owner · reprice selected held bill")
        self.reprice_button.clicked.connect(self._reprice)
        other_layout.addWidget(self.reprice_button)
        self.split.addWidget(other)
        self.split.setStretchFactor(0, 3)
        self.split.setStretchFactor(1, 2)
        layout.addWidget(self.split, 1)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if hasattr(self, "split"):
            self.split.setOrientation(
                Qt.Orientation.Vertical if self.width() < 820 else Qt.Orientation.Horizontal
            )

    @staticmethod
    def _table() -> QTableWidget:
        table = QTableWidget(0, 4)
        table.setHorizontalHeaderLabels(["Type", "Status", "Total", "Version"])
        table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        table.setAccessibleName("Bills list")
        return table

    def refresh(self) -> None:
        self.own_bills = [
            bill
            for bill in self.host.call_service(billing_service.list_bills)
            if bill.status in {"draft", "held"}
        ]
        self._fill(self.own_table, self.own_bills)
        self.other_bills = []
        self.other_table.setRowCount(0)
        self.load_other.setVisible(self.host.can_access_other_bills)
        self.resume_other.setVisible(self.host.can_access_other_bills)
        self.reprice_button.setVisible(self.host.is_owner)

    @staticmethod
    def _fill(table: QTableWidget, bills) -> None:
        table.setRowCount(len(bills))
        for row, bill in enumerate(bills):
            for col, value in enumerate(
                (
                    bill.bill_type.title(),
                    bill.status.title(),
                    rupees(bill.final_total_paise),
                    f"v{bill.version}",
                )
            ):
                cell = QTableWidgetItem(value)
                if col == 0:
                    cell.setData(Qt.ItemDataRole.UserRole, bill.id)
                table.setItem(row, col, cell)

    def _selected(self, table: QTableWidget, source) -> models.Bill | None:
        row = table.currentRow()
        if row < 0:
            return None
        bill_id = table.item(row, 0).data(Qt.ItemDataRole.UserRole)
        return next((bill for bill in source if bill.id == bill_id), None)

    def _load_other(self) -> None:
        prompt = ReasonPrompt(
            "Access team held bills", "Reason for viewing another cashier's held bill", self
        )
        if prompt.exec() != prompt.DialogCode.Accepted:
            return
        try:
            self.other_bills = self.host.call_service(
                billing_service.list_other_held_bills,
                reason=prompt.reason(),
            )
            self._fill(self.other_table, self.other_bills)
        except Exception as error:
            self.host.show_error(error)

    def _resume(self, other: bool) -> None:
        table, source = (
            (self.other_table, self.other_bills) if other else (self.own_table, self.own_bills)
        )
        bill = self._selected(table, source)
        if bill is None or bill.status != "held":
            QMessageBox.information(self, "Select a held bill", "Choose a held bill to resume.")
            return
        reason = ReasonPrompt("Resume bill", "Reason for resuming this bill", self)
        if reason.exec() != reason.DialogCode.Accepted:
            return
        if self.host.perform(
            billing_service.resume_bill,
            bill_id=bill.id,
            expected_version=bill.version,
            reason=reason.reason(),
        ):
            self.host.current_bill_id = bill.id
            self.host.show_page("pos")

    def _discard(self, other: bool) -> None:
        table, source = (
            (self.other_table, self.other_bills) if other else (self.own_table, self.own_bills)
        )
        bill = self._selected(table, source)
        if bill is None:
            return
        if not confirm_action(
            self, "Discard bill", "This bill will be marked discarded and retained in history."
        ):
            return
        reason = ReasonPrompt("Discard bill", "Reason for discarding", self)
        if reason.exec() != reason.DialogCode.Accepted:
            return
        if self.host.perform(
            billing_service.discard_bill,
            bill_id=bill.id,
            expected_version=bill.version,
            reason=reason.reason(),
        ):
            self.host.refresh_all()

    def _reprice(self) -> None:
        selected = self._selected(self.other_table, self.other_bills)
        if selected is None:
            selected = self._selected(self.own_table, self.own_bills)
        if selected is None or selected.status != "held":
            QMessageBox.information(
                self, "Select a held bill", "Choose a held bill before repricing."
            )
            return
        access = ReasonPrompt(
            "Open held bill for repricing", "Reason for accessing this held bill", self
        )
        if access.exec() != access.DialogCode.Accepted:
            return
        try:
            bill = self.host.call_service(
                billing_service.get_bill,
                bill_id=selected.id,
                reason=access.reason(),
            )
        except Exception as error:
            self.host.show_error(error)
            return
        if not bill.items:
            QMessageBox.information(
                self, "No bill lines", "This held bill has no lines to reprice."
            )
            return
        choices = [
            f"{line.product_name_snapshot} · {rupees(line.unit_price_paise)}" for line in bill.items
        ]
        choice, accepted = QInputDialogCompat.choose(self, "Select a held bill line", choices)
        if not accepted:
            return
        line = bill.items[choices.index(choice)]
        prompt = SecretPrompt(
            "Reprice held bill line",
            [("price", "New unit price (₹)"), ("reason", "Mandatory repricing reason")],
            self,
        )
        prompt.inputs["price"].setEchoMode(QLineEdit.EchoMode.Normal)
        prompt.inputs["reason"].setEchoMode(QLineEdit.EchoMode.Normal)
        if prompt.exec() != prompt.DialogCode.Accepted:
            return
        try:
            price = parse_rupees(prompt.values()["price"])
            reason = prompt.values()["reason"].strip()
            if not reason:
                raise ValueError("A repricing reason is required.")
        except ValueError as error:
            self.host.show_error(error)
            return
        if self.host.perform(
            billing_service.reprice_held_bill_item,
            bill_id=bill.id,
            item_id=line.id,
            expected_version=bill.version,
            new_unit_price_paise=price,
            reason=reason,
        ):
            self.host.refresh_all()


class ShiftPage(QWidget):
    def __init__(self, host) -> None:
        super().__init__()
        self.host = host
        layout = _page(
            "Business day & shifts",
            "Service control",
            "A business day stays open until every shift and active draft is resolved.",
        )
        self.setLayout(layout)
        self.status = QLabel("Loading operational status…")
        self.status.setWordWrap(True)
        self.status.setStyleSheet("font-size:17px;font-weight:650;")
        layout.addWidget(self.status)
        actions = QHBoxLayout()
        self.open_day = button("Open business day", accent=True)
        self.close_day = button("Close business day", danger=True)
        self.open_shift = button("Open my shift", positive=True)
        self.close_shift = button("Close selected shift")
        actions.addWidget(self.open_day)
        actions.addWidget(self.close_day)
        actions.addWidget(self.open_shift)
        actions.addWidget(self.close_shift)
        layout.addLayout(actions)
        self.table = QTableWidget(0, 8)
        self.table.setHorizontalHeaderLabels(
            [
                "Staff",
                "Status",
                "Opened",
                "Closed",
                "Opening cash",
                "Expected cash",
                "Counted cash",
                "Difference",
            ]
        )
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setAccessibleName("Business day shifts")
        layout.addWidget(self.table, 1)
        self.open_day.clicked.connect(self._open_day)
        self.close_day.clicked.connect(self._close_day)
        self.open_shift.clicked.connect(self._open_shift)
        self.close_shift.clicked.connect(self._close_shift)

    def refresh(self) -> None:
        day, own, shifts = self.host.call_service(operations_query_service.get_operational_status)
        if day is None:
            self.status.setText(
                "No business day is open. Owner must open today's Asia/Kolkata business date."
            )
        else:
            self.status.setText(
                f"Business date {day.business_date:%d %B %Y} · {len([s for s in shifts if s.status == 'open'])} visible open shift(s) · Your shift {'open' if own else 'closed'}"
            )
        self.open_day.setEnabled(day is None and self.host.is_owner)
        self.close_day.setEnabled(day is not None and self.host.can_close_day)
        self.open_shift.setEnabled(day is not None and own is None)
        self.table.setRowCount(len(shifts))
        for row, shift in enumerate(shifts):
            diff_text = "—"
            if shift.cash_difference_paise is not None:
                sign = "+" if shift.cash_difference_paise > 0 else "−" if shift.cash_difference_paise < 0 else ""
                diff_text = f"{sign}{rupees(abs(shift.cash_difference_paise))}"
            fields = (
                shift.owner.name,
                shift.status.title(),
                shift.opened_at.astimezone(timezone(timedelta(hours=5, minutes=30))).strftime(
                    "%d %b · %H:%M IST"
                ),
                shift.closed_at.astimezone(timezone(timedelta(hours=5, minutes=30))).strftime(
                    "%d %b · %H:%M IST"
                )
                if shift.closed_at
                else "—",
                rupees(shift.opening_cash_paise),
                rupees(shift.expected_cash_paise) if shift.expected_cash_paise is not None else "—",
                rupees(shift.counted_cash_paise) if shift.counted_cash_paise is not None else "—",
                diff_text,
            )
            for col, value in enumerate(fields):
                item = QTableWidgetItem(value)
                if col == 0:
                    item.setData(Qt.ItemDataRole.UserRole, shift.id)
                    item.setData(Qt.ItemDataRole.UserRole + 1, shift.user_id)
                self.table.setItem(row, col, item)
        self.table.resizeColumnsToContents()
        self.close_shift.setEnabled(self.table.rowCount() > 0)

    def _open_day(self) -> None:
        if self.host.perform(business_day_service.open_business_day):
            self.host.refresh_all()

    def _close_day(self) -> None:
        if not confirm_action(
            self,
            "Close business day",
            "Close this day? Open shifts and draft or held bills will block closing.",
        ):
            return
        if self.host.perform(business_day_service.close_business_day):
            self.host.refresh_all()

    def _open_shift(self) -> None:
        prompt = SecretPrompt("Open shift", [("cash", "Opening cash (₹)")], self)
        prompt.inputs["cash"].setEchoMode(QLineEdit.EchoMode.Normal)
        prompt.inputs["cash"].setText("0.00")
        if prompt.exec() != prompt.DialogCode.Accepted:
            return
        try:
            amount = parse_rupees(prompt.values()["cash"])
        except ValueError as error:
            self.host.show_error(error)
            return
        if self.host.perform(shift_service.open_shift, opening_cash_paise=amount):
            self.host.refresh_all()

    def _close_shift(self) -> None:
        row = self.table.currentRow()
        if row < 0:
            QMessageBox.information(self, "Select a shift", "Choose an open shift from the list.")
            return
        shift_id = self.table.item(row, 0).data(Qt.ItemDataRole.UserRole)
        target_user_id = self.table.item(row, 0).data(Qt.ItemDataRole.UserRole + 1)
        shift = next(
            (
                entry
                for entry in self.host.call_service(
                    operations_query_service.get_operational_status
                )[2]
                if entry.id == shift_id
            ),
            None,
        )
        if shift is None or shift.status != "open":
            QMessageBox.information(self, "Shift already closed", "Choose an open shift.")
            return
        fields = [
            ("cash", "Counted cash (₹)"),
            ("difference_reason", "Reason if cash differs from expected"),
        ]
        if target_user_id != self.host.auth_session.user_id:
            fields.append(("reason", "Reason for manager close"))
        prompt = SecretPrompt("Close shift", fields, self)
        prompt.inputs["cash"].setEchoMode(QLineEdit.EchoMode.Normal)
        prompt.inputs["cash"].setText("0.00")
        if "reason" in prompt.inputs:
            prompt.inputs["reason"].setEchoMode(QLineEdit.EchoMode.Normal)
        prompt.inputs["difference_reason"].setEchoMode(QLineEdit.EchoMode.Normal)
        if prompt.exec() != prompt.DialogCode.Accepted:
            return
        try:
            amount = parse_rupees(prompt.values()["cash"])
        except ValueError as error:
            self.host.show_error(error)
            return
        reason = prompt.values().get("reason") or None
        difference_reason = prompt.values().get("difference_reason") or None
        if target_user_id != self.host.auth_session.user_id and not reason:
            self.host.show_error(ValueError("A reason is required to close another user's shift."))
            return
        if self.host.perform(
            shift_service.close_shift,
            shift_id=shift.id,
            counted_cash_paise=amount,
            reason=reason,
            cash_difference_reason=difference_reason,
        ):
            self.host.refresh_all()


class CatalogPage(QWidget):
    def __init__(self, host) -> None:
        super().__init__()
        self.host = host
        self.selected_product_id: int | None = None
        self.selected_category_id: int | None = None
        layout = _page(
            "Dish book",
            "Catalog",
            "Dish codes are sequential and immutable. Price changes are owner-only and audited.",
        )
        self.setLayout(layout)
        self.tabs = QSplitter(Qt.Orientation.Horizontal)
        self.categories_table = QTableWidget(0, 3)
        self.categories_table.setHorizontalHeaderLabels(["Category", "Status", "Order"])
        self.categories_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.categories_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.categories_table.itemSelectionChanged.connect(self._select_category)
        cat_panel = panel()
        cat_layout = QVBoxLayout(cat_panel)
        cat_header = QHBoxLayout()
        cat_header.addWidget(QLabel("CATEGORIES"))
        self.category_clear = button("New")
        self.category_clear.setAccessibleName("Clear category selection")
        self.category_clear.clicked.connect(self._clear_category_selection)
        cat_header.addStretch(1)
        cat_header.addWidget(self.category_clear)
        cat_layout.addLayout(cat_header)
        cat_layout.addWidget(self.categories_table, 1)
        cat_form = QHBoxLayout()
        self.category_name = QLineEdit()
        self.category_name.setAccessibleName("Category name")
        self.category_name.setPlaceholderText("Category name")
        self.category_save = button("Create category", accent=True)
        self.category_toggle = button("Activate / deactivate")
        self.category_save.clicked.connect(self._save_category)
        self.category_toggle.clicked.connect(self._toggle_category)
        cat_form.addWidget(self.category_name, 1)
        cat_form.addWidget(self.category_save)
        cat_form.addWidget(self.category_toggle)
        cat_layout.addLayout(cat_form)
        self.tabs.addWidget(cat_panel)

        prod_panel = panel()
        prod_layout = QVBoxLayout(prod_panel)
        prod_header = QHBoxLayout()
        prod_header.addWidget(QLabel("DISHES"))
        self.product_clear = button("New dish")
        self.product_clear.setAccessibleName("Clear dish selection")
        self.product_clear.clicked.connect(self._clear_product_selection)
        prod_header.addStretch(1)
        prod_header.addWidget(self.product_clear)
        prod_layout.addLayout(prod_header)

        search_row = QHBoxLayout()
        self.product_search = QLineEdit()
        self.product_search.setAccessibleName("Search dishes in catalog")
        self.product_search.setPlaceholderText("Search dish code or name")
        self.product_search.textChanged.connect(self._refresh_products_table)
        self.product_filter_category = QComboBox()
        self.product_filter_category.setAccessibleName("Filter catalog by category")
        self.product_filter_category.currentIndexChanged.connect(self._refresh_products_table)
        self.product_filter_state = QComboBox()
        self.product_filter_state.setAccessibleName("Filter catalog by availability")
        self.product_filter_state.addItem("All states", "all")
        self.product_filter_state.addItem("Available only", "available")
        self.product_filter_state.addItem("Unavailable only", "unavailable")
        self.product_filter_state.addItem("Inactive only", "inactive")
        self.product_filter_state.currentIndexChanged.connect(self._refresh_products_table)
        search_row.addWidget(self.product_search, 2)
        search_row.addWidget(self.product_filter_category, 1)
        search_row.addWidget(self.product_filter_state, 1)
        prod_layout.addLayout(search_row)

        self.product_table = QTableWidget(0, 5)
        self.product_table.setHorizontalHeaderLabels(["Code", "Name", "Category", "Price", "State"])
        self.product_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.product_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.product_table.itemSelectionChanged.connect(self._select_product)
        prod_layout.addWidget(self.product_table, 1)
        form = QFormLayout()
        self.product_name = QLineEdit()
        self.product_name.setAccessibleName("Dish name in English")
        self.product_tamil = QLineEdit()
        self.product_tamil.setAccessibleName("Dish name in Tamil")
        self.product_category = QComboBox()
        self.product_category.setAccessibleName("Dish category")
        self.product_price = _money_input()
        self.product_price.setAccessibleName("Dish selling price in rupees")
        self.food_type = QComboBox()
        self.food_type.setAccessibleName("Dish food type")
        self.food_type.addItem("Vegetarian", "veg")
        self.food_type.addItem("Non-vegetarian", "non-veg")
        form.addRow("Dish name", self.product_name)
        form.addRow("Tamil name", self.product_tamil)
        form.addRow("Category", self.product_category)
        form.addRow("Selling price (₹)", self.product_price)
        form.addRow("Food type", self.food_type)
        prod_layout.addLayout(form)
        buttons = QGridLayout()
        self.save_product = button("Create dish", accent=True)
        self.update_product = button("Save details")
        self.toggle_product = button("Activate / deactivate")
        self.availability = button("Toggle availability", positive=True)
        self.change_price = button("Change price")
        for idx, control in enumerate(
            (
                self.save_product,
                self.update_product,
                self.toggle_product,
                self.availability,
                self.change_price,
            )
        ):
            buttons.addWidget(control, idx // 3, idx % 3)
        prod_layout.addLayout(buttons)
        self.save_product.clicked.connect(self._create_product)
        self.update_product.clicked.connect(self._update_product)
        self.toggle_product.clicked.connect(self._toggle_product)
        self.availability.clicked.connect(self._toggle_availability)
        self.change_price.clicked.connect(self._change_price)
        self.tabs.addWidget(prod_panel)
        self.tabs.setStretchFactor(0, 2)
        self.tabs.setStretchFactor(1, 3)
        layout.addWidget(self.tabs, 1)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if hasattr(self, "tabs"):
            self.tabs.setOrientation(
                Qt.Orientation.Vertical if self.width() < 860 else Qt.Orientation.Horizontal
            )

    def refresh(self) -> None:
        categories = self.host.call_service(category_service.list_categories, active_only=False)
        self.categories_table.setRowCount(len(categories))
        selected_filter_cat = self.product_filter_category.currentData()
        self.product_category.clear()
        self.product_filter_category.blockSignals(True)
        self.product_filter_category.clear()
        self.product_filter_category.addItem("All categories", None)
        for category in categories:
            row = categories.index(category)
            values = (
                category.name,
                "Active" if category.is_active else "Inactive",
                str(category.sort_order),
            )
            for col, value in enumerate(values):
                item = QTableWidgetItem(value)
                if col == 0:
                    item.setData(Qt.ItemDataRole.UserRole, category.id)
                self.categories_table.setItem(row, col, item)
            self.product_filter_category.addItem(category.name, category.id)
            if category.is_active:
                self.product_category.addItem(category.name, category.id)
        if selected_filter_cat is not None:
            idx = self.product_filter_category.findData(selected_filter_cat)
            if idx >= 0:
                self.product_filter_category.setCurrentIndex(idx)
        self.product_filter_category.blockSignals(False)
        self.categories_table.resizeColumnsToContents()
        self._refresh_products_table()
        can_manage = self.host.can_manage_catalog
        self.category_save.setEnabled(can_manage)
        self.category_name.setEnabled(can_manage)
        self.category_toggle.setEnabled(can_manage and self.selected_category_id is not None)
        self.save_product.setEnabled(can_manage)
        self.update_product.setEnabled(can_manage and self.selected_product_id is not None)
        self.toggle_product.setEnabled(can_manage and self.selected_product_id is not None)
        self.change_price.setEnabled(self.host.is_owner and self.selected_product_id is not None)
        self.availability.setEnabled(
            self.host.can_toggle_availability and self.selected_product_id is not None
        )

    def _refresh_products_table(self, *_args) -> None:
        if not hasattr(self, "product_table"):
            return
        cat_filter = self.product_filter_category.currentData()
        state_filter = self.product_filter_state.currentData()
        products = self.host.call_service(
            product_service.search_products,
            query=self.product_search.text(),
            category_id=cat_filter,
            active_only=(state_filter in {"available", "unavailable"}),
            include_unavailable=(state_filter != "available"),
        )
        if state_filter == "unavailable":
            products = [p for p in products if p.is_active and not p.is_available]
        elif state_filter == "inactive":
            products = [p for p in products if not p.is_active]
        self.product_table.setRowCount(len(products))
        for row, product in enumerate(products):
            values = (
                product.product_code,
                product.name_en,
                product.category.name,
                rupees(product.current_price_paise),
                "Inactive"
                if not product.is_active
                else "Available"
                if product.is_available
                else "Unavailable",
            )
            for col, value in enumerate(values):
                item = QTableWidgetItem(value)
                if col == 0:
                    item.setData(Qt.ItemDataRole.UserRole, product.id)
                self.product_table.setItem(row, col, item)
        self.product_table.resizeColumnsToContents()

    def _clear_category_selection(self) -> None:
        self.categories_table.clearSelection()
        self.selected_category_id = None
        self.category_name.clear()
        self.category_save.setText("Create category")
        self.category_toggle.setEnabled(False)

    def _clear_product_selection(self) -> None:
        self.product_table.clearSelection()
        self.selected_product_id = None
        self.product_name.clear()
        self.product_tamil.clear()
        self.product_price.setText("0.00")
        self.update_product.setEnabled(False)
        self.toggle_product.setEnabled(False)
        self.change_price.setEnabled(False)
        self.availability.setEnabled(False)

    def _select_category(self) -> None:
        row = self.categories_table.currentRow()
        self.selected_category_id = (
            self.categories_table.item(row, 0).data(Qt.ItemDataRole.UserRole) if row >= 0 else None
        )
        if row >= 0:
            self.category_name.setText(self.categories_table.item(row, 0).text())
        self.category_save.setText(
            "Update category" if self.selected_category_id else "Create category"
        )
        self.category_toggle.setEnabled(
            self.host.can_manage_catalog and self.selected_category_id is not None
        )

    def _save_category(self) -> None:
        name = self.category_name.text().strip()
        if not name:
            self.host.show_error(ValueError("Enter a category name."))
            return
        if self.selected_category_id:
            action = lambda: self.host.call_service(
                category_service.update_category, category_id=self.selected_category_id, name=name
            )
        else:
            action = lambda: self.host.call_service(category_service.create_category, name=name)
        if self.host.perform(action):
            self.category_name.clear()
            self.selected_category_id = None
            self.host.refresh_all()

    def _toggle_category(self) -> None:
        if self.selected_category_id is None:
            return
        row = self.categories_table.currentRow()
        active = self.categories_table.item(row, 1).text() != "Active"
        if self.host.perform(
            category_service.set_category_active,
            category_id=self.selected_category_id,
            is_active=active,
        ):
            self.host.refresh_all()

    def _select_product(self) -> None:
        row = self.product_table.currentRow()
        if row < 0:
            self.selected_product_id = None
            return
        self.selected_product_id = self.product_table.item(row, 0).data(Qt.ItemDataRole.UserRole)
        try:
            product = self.host.call_service(
                product_service.get_product, product_id=self.selected_product_id
            )
        except Exception as error:
            self.host.show_error(error)
            return
        self.product_name.setText(product.name_en)
        self.product_tamil.setText(product.name_ta or "")
        self.product_price.setText(f"{product.current_price_paise / 100:.2f}")
        self.product_category.setCurrentIndex(
            max(0, self.product_category.findData(product.category_id))
        )
        self.food_type.setCurrentIndex(max(0, self.food_type.findData(product.food_type)))
        self.update_product.setEnabled(self.host.can_manage_catalog)
        self.toggle_product.setEnabled(self.host.can_manage_catalog)
        self.change_price.setEnabled(self.host.is_owner)
        self.availability.setEnabled(self.host.can_toggle_availability)

    def _create_product(self) -> None:
        try:
            price = parse_rupees(self.product_price.text())
        except ValueError as error:
            self.host.show_error(error)
            return
        category_id = self.product_category.currentData()
        if category_id is None:
            self.host.show_error(ValueError("Create an active category first."))
            return
        if self.host.perform(
            product_service.create_product,
            name_en=self.product_name.text().strip(),
            name_ta=self.product_tamil.text().strip() or None,
            category_id=category_id,
            current_price_paise=price,
            food_type=self.food_type.currentData(),
        ):
            self.product_name.clear()
            self.product_tamil.clear()
            self.host.refresh_all()

    def _update_product(self) -> None:
        if self.selected_product_id is None:
            return
        if self.host.perform(
            product_service.update_product,
            product_id=self.selected_product_id,
            name_en=self.product_name.text().strip(),
            name_ta=self.product_tamil.text().strip() or None,
            category_id=self.product_category.currentData(),
            food_type=self.food_type.currentData(),
        ):
            self.host.refresh_all()

    def _toggle_product(self) -> None:
        if self.selected_product_id is None:
            return
        row = self.product_table.currentRow()
        active = self.product_table.item(row, 4).text() == "Inactive"
        if self.host.perform(
            product_service.set_product_active,
            product_id=self.selected_product_id,
            is_active=active,
        ):
            self.host.refresh_all()

    def _toggle_availability(self) -> None:
        if self.selected_product_id is None:
            return
        row = self.product_table.currentRow()
        available = self.product_table.item(row, 4).text() == "Unavailable"
        if self.host.perform(
            product_service.set_product_availability,
            product_id=self.selected_product_id,
            is_available=available,
        ):
            self.host.refresh_all()

    def _change_price(self) -> None:
        if self.selected_product_id is None:
            return
        try:
            price = parse_rupees(self.product_price.text())
        except ValueError as error:
            self.host.show_error(error)
            return
        prompt = ReasonPrompt("Change selling price", "Reason for changing the catalog price", self)
        if prompt.exec() != prompt.DialogCode.Accepted:
            return
        if self.host.perform(
            product_service.change_product_price,
            product_id=self.selected_product_id,
            new_price_paise=price,
            reason=prompt.reason(),
        ):
            self.host.refresh_all()


class UsersPage(QWidget):
    def __init__(self, host) -> None:
        super().__init__()
        self.host = host
        self.selected_user_id: int | None = None
        layout = _page(
            "Staff book",
            "Owner access",
            "Staff passwords are hashed; first sign-in requires a password change.",
        )
        self.setLayout(layout)
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["Staff code", "Name", "Role", "Status", "Lock"])
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.itemSelectionChanged.connect(self._select)
        layout.addWidget(self.table, 2)
        form = QFormLayout()
        self.code = QLineEdit()
        self.code.setAccessibleName("New staff code")
        self.name = QLineEdit()
        self.name.setAccessibleName("Staff name")
        self.role = QComboBox()
        self.role.setAccessibleName("Staff role")
        for role in ("Cashier", "In-charge", "Owner"):
            self.role.addItem(role, role)
        self.password = QLineEdit()
        self.password.setAccessibleName("Initial staff password")
        self.password.setMaxLength(6)
        self.password.setPlaceholderText("4 to 6 digits (0-9)")
        self.password.setEchoMode(QLineEdit.EchoMode.Password)
        self.joining_date = QDateEdit()
        self.joining_date.setAccessibleName("Staff joining date")
        self.joining_date.lineEdit().setAccessibleName("Staff joining date")
        self.joining_date.setCalendarPopup(True)
        self.joining_date.setDate(date.today())
        form.addRow("Staff code", self.code)
        form.addRow("Name", self.name)
        form.addRow("Role", self.role)
        form.addRow("Initial password", self.password)
        form.addRow("Joining date", self.joining_date)
        layout.addLayout(form)
        actions = QGridLayout()
        self.new_user_button = button("New / clear")
        self.create = button("Create staff account", accent=True)
        self.save = button("Save name")
        self.change_role = button("Change role")
        self.toggle = button("Activate / deactivate")
        self.reset_password_button = button("Reset password")
        self.unlock_button = button("Unlock account")
        for idx, control in enumerate(
            (
                self.new_user_button,
                self.create,
                self.save,
                self.change_role,
                self.toggle,
                self.reset_password_button,
                self.unlock_button,
            )
        ):
            actions.addWidget(control, idx // 4, idx % 4)
        layout.addLayout(actions)
        self.new_user_button.clicked.connect(self._clear_selection)
        self.create.clicked.connect(self._create)
        self.save.clicked.connect(self._save)
        self.change_role.clicked.connect(self._change_role)
        self.toggle.clicked.connect(self._toggle)
        self.reset_password_button.clicked.connect(self._reset_password)
        self.unlock_button.clicked.connect(self._unlock_user)

    def refresh(self) -> None:
        users = self.host.call_service(user_service.list_users)
        self.table.setRowCount(len(users))
        now = datetime.now(UTC)
        for row, user in enumerate(users):
            locked = (user.locked_until is not None and user.locked_until > now) or (
                user.pin_locked_until is not None and user.pin_locked_until > now
            )
            for col, value in enumerate(
                (
                    user.user_code,
                    user.name,
                    user.role.name,
                    "Active" if user.is_active else "Inactive",
                    "Locked" if locked else "OK",
                )
            ):
                item = QTableWidgetItem(value)
                if col == 0:
                    item.setData(Qt.ItemDataRole.UserRole, user.id)
                self.table.setItem(row, col, item)
        self.table.resizeColumnsToContents()
        self._clear_selection()

    def _clear_selection(self) -> None:
        self.table.clearSelection()
        self.selected_user_id = None
        self.code.clear()
        self.name.clear()
        self.password.clear()
        self.code.setEnabled(self.host.is_owner)
        self.create.setEnabled(self.host.is_owner)
        self.save.setEnabled(False)
        self.change_role.setEnabled(False)
        self.toggle.setEnabled(False)
        self.reset_password_button.setEnabled(False)
        self.unlock_button.setEnabled(False)

    def _select(self) -> None:
        row = self.table.currentRow()
        if row < 0:
            self.selected_user_id = None
            return
        self.selected_user_id = self.table.item(row, 0).data(Qt.ItemDataRole.UserRole)
        self.code.setText(self.table.item(row, 0).text())
        self.code.setEnabled(False)
        self.name.setText(self.table.item(row, 1).text())
        self.role.setCurrentIndex(self.role.findData(self.table.item(row, 2).text()))
        self.create.setEnabled(False)
        self.save.setEnabled(self.host.is_owner)
        self.change_role.setEnabled(self.host.is_owner)
        self.toggle.setEnabled(self.host.is_owner)
        self.reset_password_button.setEnabled(self.host.is_owner)
        self.unlock_button.setEnabled(self.host.is_owner)

    def _create(self) -> None:
        if not self.password.text():
            self.host.show_error(ValueError("Enter an initial password."))
            return
        if self.host.perform(
            user_service.create_user,
            user_code=self.code.text().strip(),
            name=self.name.text().strip(),
            role_name=self.role.currentData(),
            password=self.password.text(),
            joining_date=self.joining_date.date().toPython(),
        ):
            self.password.clear()
            self.code.clear()
            self.name.clear()
            self.selected_user_id = None
            self.host.refresh_all()

    def _save(self) -> None:
        if self.selected_user_id is None:
            return
        if self.host.perform(
            user_service.edit_user, user_id=self.selected_user_id, name=self.name.text().strip()
        ):
            self.host.refresh_all()

    def _change_role(self) -> None:
        if self.selected_user_id is None:
            return
        if self.host.perform(
            user_service.change_user_role,
            user_id=self.selected_user_id,
            role_name=self.role.currentData(),
        ):
            self.host.refresh_all()

    def _toggle(self) -> None:
        if self.selected_user_id is None:
            return
        active = self.table.item(self.table.currentRow(), 3).text() != "Active"
        if self.host.perform(
            user_service.set_user_active, user_id=self.selected_user_id, is_active=active
        ):
            self.host.refresh_all()

    def _reset_password(self) -> None:
        if self.selected_user_id is None:
            return
        prompt = SecretPrompt(
            "Reset staff password",
            [("temp_pw", "New temporary password"), ("confirm_pw", "Confirm temporary password")],
            self,
        )
        prompt.inputs["temp_pw"].setMaxLength(6)
        prompt.inputs["temp_pw"].setPlaceholderText("4 to 6 digits (0-9)")
        prompt.inputs["confirm_pw"].setMaxLength(6)
        prompt.inputs["confirm_pw"].setPlaceholderText("4 to 6 digits (0-9)")
        if prompt.exec() != prompt.DialogCode.Accepted:
            return
        values = prompt.values()
        if not values["temp_pw"] or values["temp_pw"] != values["confirm_pw"]:
            self.host.show_error(ValueError("Enter matching temporary passwords."))
            return
        if self.host.perform(
            user_service.reset_user_password,
            user_id=self.selected_user_id,
            temporary_password=values["temp_pw"],
        ):
            QMessageBox.information(
                self,
                "Password reset",
                "Temporary password saved. Staff must change it at their next sign-in.",
            )
            self.host.refresh_all()

    def _unlock_user(self) -> None:
        if self.selected_user_id is None:
            return
        if self.host.perform(user_service.unlock_user, user_id=self.selected_user_id):
            QMessageBox.information(self, "Account unlocked", "Login and PIN lockouts cleared.")
            self.host.refresh_all()


class SettingsPage(QWidget):
    def __init__(self, host) -> None:
        super().__init__()
        self.host = host
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(10)
        outer.addWidget(heading(
            "House settings",
            "Owner controls",
            "Discount, receipt preview and recovery settings for this installation.",
        ))
        self.settings_scroll = QScrollArea()
        self.settings_scroll.setWidgetResizable(True)
        self.settings_content = QWidget()
        layout = QVBoxLayout(self.settings_content)
        layout.setContentsMargins(0, 0, 8, 0)
        layout.setSpacing(13)
        policy = panel()
        policy_layout = QVBoxLayout(policy)
        policy_layout.addWidget(QLabel("ROLE DISCOUNT LIMITS"))
        self.policy_labels: dict[str, QLabel] = {}
        for role in ("Cashier", "In-charge", "Owner"):
            label = QLabel(f"{role} · Loading")
            label.setStyleSheet("font-size:16px;font-weight:700;")
            self.policy_labels[role] = label
            policy_layout.addWidget(label)
        form = QFormLayout()
        self.policy_role = QComboBox()
        self.policy_role.setAccessibleName("Discount policy role")
        self.policy_role.addItem("Cashier", "Cashier")
        self.policy_role.addItem("In-charge", "In-charge")
        self.policy_limit = QLineEdit()
        self.policy_limit.setAccessibleName("Maximum discount percentage")
        self.policy_limit.setPlaceholderText("For example 5 or 10 (%)")
        self.policy_reason = QLineEdit()
        self.policy_reason.setAccessibleName("Reason for discount policy change")
        self.policy_reason.setPlaceholderText("Mandatory reason")
        form.addRow("Role", self.policy_role)
        form.addRow("Maximum percent", self.policy_limit)
        form.addRow("Change reason", self.policy_reason)
        policy_layout.addLayout(form)
        self.save_policy = button("Save discount limit", accent=True)
        self.save_policy.clicked.connect(self._save_policy)
        policy_layout.addWidget(self.save_policy)
        layout.addWidget(policy)

        second = QHBoxLayout()
        pin_panel = panel(inset=True)
        pin_layout = QVBoxLayout(pin_panel)
        pin_layout.addWidget(QLabel("YOUR APPROVAL PIN"))
        pin_layout.addWidget(
            QLabel("Owner and In-charge can set a six-digit approval PIN for discounts.")
        )
        self.set_pin_button = button("Set or change my PIN")
        self.set_pin_button.clicked.connect(self._set_pin)
        pin_layout.addWidget(self.set_pin_button)
        second.addWidget(pin_panel)
        quantity = panel(inset=True)
        quantity_layout = QVBoxLayout(quantity)
        quantity_layout.addWidget(QLabel("MAXIMUM QUANTITY PER LINE"))
        self.quantity_value = QLineEdit("99")
        self.quantity_value.setAccessibleName("Maximum quantity per bill line")
        self.save_quantity = button("Save line limit")
        self.save_quantity.clicked.connect(self._save_quantity)
        quantity_layout.addWidget(self.quantity_value)
        quantity_layout.addWidget(self.save_quantity)
        second.addWidget(quantity)
        layout.addLayout(second)

        receipt_panel = panel()
        receipt_layout = QVBoxLayout(receipt_panel)
        receipt_layout.addWidget(QLabel("RECEIPT PREVIEW & RESTAURANT DETAILS"))
        self.printing_notice = QLabel(
            "On-screen receipt previews are available. Physical printing will be available "
            "in a future release; this release does not need a printer or printer driver."
        )
        self.printing_notice.setWordWrap(True)
        self.printing_notice.setAccessibleName("Physical printing availability notice")
        receipt_layout.addWidget(self.printing_notice)
        receipt_form = QFormLayout()
        self.preview_width = QComboBox()
        self.preview_width.setAccessibleName("Receipt preview width")
        self.preview_width.addItem("Narrow preview · 58 mm", 58)
        self.preview_width.addItem("Wide preview · 80 mm", 80)
        receipt_form.addRow("Preview width", self.preview_width)
        self.receipt_font = QComboBox()
        self.receipt_font.setAccessibleName("Receipt preview font")
        receipt_form.addRow("Receipt font", self.receipt_font)
        self.restaurant_name = QLineEdit()
        self.restaurant_name.setAccessibleName("Restaurant name on receipt preview")
        self.restaurant_name.setMaxLength(120)
        self.restaurant_subtitle = QLineEdit()
        self.restaurant_subtitle.setAccessibleName("Restaurant subtitle on receipt preview")
        self.restaurant_subtitle.setMaxLength(160)
        self.restaurant_address = QLineEdit()
        self.restaurant_address.setAccessibleName("Restaurant address on receipt preview")
        self.restaurant_address.setMaxLength(500)
        self.restaurant_phone = QLineEdit()
        self.restaurant_phone.setAccessibleName("Restaurant contact on receipt preview")
        self.restaurant_phone.setMaxLength(80)
        receipt_form.addRow("Restaurant name", self.restaurant_name)
        receipt_form.addRow("Subtitle", self.restaurant_subtitle)
        receipt_form.addRow("Address", self.restaurant_address)
        receipt_form.addRow("Contact", self.restaurant_phone)
        receipt_layout.addLayout(receipt_form)
        self.save_receipt_settings = button("Save receipt preview details", accent=True)
        self.save_receipt_settings.clicked.connect(self._save_receipt_settings)
        receipt_layout.addWidget(self.save_receipt_settings)
        layout.addWidget(receipt_panel)

        recovery_panel = panel(inset=True)
        recovery_layout = QVBoxLayout(recovery_panel)
        recovery_layout.addWidget(QLabel("ENCRYPTED BACKUP AND RESTORE"))
        recovery_text = QLabel(
            "Backups use an encryption key that is not stored here. Keep it outside this computer. "
            "Restore always writes a new database and selects it for the next launch."
        )
        recovery_text.setWordWrap(True)
        recovery_layout.addWidget(recovery_text)
        recovery_layout.addWidget(QLabel("Recent encrypted backup files"))
        self.backup_history = QListWidget()
        self.backup_history.setObjectName("backupHistory")
        self.backup_history.setAccessibleName("Recent encrypted backup files")
        self.backup_history.setMinimumHeight(80)
        recovery_layout.addWidget(self.backup_history)
        recovery_actions = QGridLayout()
        self.create_backup_button = button("Create encrypted backup", accent=True)
        self.verify_backup_button = button("Verify backup file")
        self.refresh_backups_button = button("Refresh backup history")
        self.restore_backup_button = button("Restore backup to a new file")
        self.create_backup_button.clicked.connect(self._create_encrypted_backup)
        self.verify_backup_button.clicked.connect(self._verify_encrypted_backup)
        self.refresh_backups_button.clicked.connect(self._refresh_backup_history)
        self.restore_backup_button.clicked.connect(self._restore_encrypted_backup)
        recovery_actions.addWidget(self.create_backup_button, 0, 0)
        recovery_actions.addWidget(self.verify_backup_button, 0, 1)
        recovery_actions.addWidget(self.refresh_backups_button, 1, 0)
        recovery_actions.addWidget(self.restore_backup_button, 1, 1)
        recovery_layout.addLayout(recovery_actions)
        layout.addWidget(recovery_panel)

        db_panel = panel()
        db_layout = QVBoxLayout(db_panel)
        db_layout.addWidget(QLabel("DATABASE & APPLICATION INFORMATION"))
        self.database_info_label = QLabel("Loading database details…")
        self.database_info_label.setWordWrap(True)
        self.database_info_label.setAccessibleName("Active database and storage information")
        db_layout.addWidget(self.database_info_label)
        db_actions = QHBoxLayout()
        self.verify_chains_button = button("Verify integrity chains")
        self.open_staff_button = button("Open staff book")
        self.verify_chains_button.clicked.connect(self._verify_chains)
        self.open_staff_button.clicked.connect(lambda: self.host.show_page("users"))
        db_actions.addWidget(self.verify_chains_button)
        db_actions.addWidget(self.open_staff_button)
        db_actions.addStretch(1)
        db_layout.addLayout(db_actions)
        layout.addWidget(db_panel)

        self._refresh_backup_history()
        layout.addStretch(1)

        self.settings_scroll.setWidget(self.settings_content)
        outer.addWidget(self.settings_scroll, 1)

    def refresh(self) -> None:
        policies = self.host.call_service(billing_service.get_role_discount_limits)
        for role in self.policy_labels:
            self.policy_labels[role].setText(f"{role} · Not configured")
        for role, limit in policies.items():
            self.policy_labels[role].setText(
                f"{role} · {'Unrestricted' if limit is None else f'{limit / 100:.2f}% maximum'}"
            )
        self.quantity_value.setText(
            str(self.host.call_service(billing_service.get_max_quantity_per_line))
        )
        self.save_policy.setEnabled(self.host.is_owner)
        self.save_quantity.setEnabled(self.host.is_owner)
        self.set_pin_button.setEnabled(self.host.actor_role in {"Owner", "In-charge"})
        config = load_printer_settings()
        index = self.preview_width.findData(config.paper_width_mm)
        self.preview_width.setCurrentIndex(max(index, 0))
        self.receipt_font.clear()
        families = sorted(QFontDatabase.families(), key=str.casefold)
        if config.font_family not in families:
            families.insert(0, config.font_family)
        self.receipt_font.addItems(families)
        self.receipt_font.setCurrentText(config.font_family)
        self.restaurant_name.setText(config.restaurant_name)
        self.restaurant_subtitle.setText(config.restaurant_subtitle)
        self.restaurant_address.setText(config.restaurant_address)
        self.restaurant_phone.setText(config.restaurant_phone)
        self._refresh_backup_history()
        self._refresh_database_info()

    def _refresh_database_info(self) -> None:
        try:
            info = self.host.call_service(backup_service.get_database_info)
        except Exception as error:
            self.database_info_label.setText(f"Could not inspect database info: {error}")
            return
        size_kb = info.database_size_bytes / 1024
        chain_ok = (
            info.integrity_status.audit_chain_ok
            and info.integrity_status.financial_chain_ok
        )
        chain_text = (
            f"Verified (audit: {info.integrity_status.audit_row_count}, "
            f"financial: {info.integrity_status.financial_row_count})"
            if chain_ok
            else "Needs attention — run Audit Logs check"
        )
        self.database_info_label.setText(
            f"Version: {info.app_version}  |  Schema revision: {info.alembic_revision or '—'}  |  "
            f"SQLite: {info.integrity or '—'} ({info.journal_mode or '—'})\n"
            f"Active database: {info.database_path} ({size_kb:.1f} KB)\n"
            f"Backups folder: {info.backup_dir}\n"
            f"Config / Logs: {info.config_dir}  |  {info.log_dir}\n"
            f"Integrity chains: {chain_text}"
        )

    def _verify_chains(self) -> None:
        try:
            status = self.host.call_service(audit_query_service.get_integrity_status)
        except Exception as error:
            self.host.show_error(error)
            return
        self._refresh_database_info()
        if status.audit_chain_ok and status.financial_chain_ok:
            QMessageBox.information(
                self,
                "Integrity verified",
                f"Audit chain ({status.audit_row_count} entries) and financial chain "
                f"({status.financial_row_count} entries) passed verification.",
            )
        else:
            QMessageBox.warning(
                self,
                "Integrity warning",
                f"Audit chain OK: {status.audit_chain_ok} | Financial chain OK: {status.financial_chain_ok}",
            )

    def _refresh_backup_history(self) -> None:
        if not hasattr(self, "backup_history"):
            return
        self.backup_history.clear()
        try:
            backups = backup_service.list_encrypted_backups()
        except OSError as error:
            self.backup_history.addItem(f"Could not read backup folder: {error}")
            return
        if not backups:
            self.backup_history.addItem("No encrypted backup files found.")
            return
        for path in backups:
            stat = path.stat()
            modified = datetime.fromtimestamp(stat.st_mtime).astimezone().strftime(
                "%Y-%m-%d %H:%M"
            )
            size_mb = stat.st_size / (1024 * 1024)
            item = QListWidgetItem(f"{path.name}  ·  {modified}  ·  {size_mb:.1f} MB")
            item.setData(Qt.ItemDataRole.UserRole, str(path))
            item.setToolTip(str(path))
            self.backup_history.addItem(item)

    def _save_receipt_settings(self) -> None:
        try:
            existing = load_printer_settings()
            config = PrinterSettings(
                printer_name=existing.printer_name,
                paper_width_mm=int(self.preview_width.currentData()),
                font_family=self.receipt_font.currentText().strip() or "Segoe UI",
                restaurant_name=self.restaurant_name.text().strip() or "THONMARABU",
                restaurant_subtitle=self.restaurant_subtitle.text().strip(),
                restaurant_address=self.restaurant_address.text().strip(),
                restaurant_phone=self.restaurant_phone.text().strip(),
            )
            save_printer_settings(config)
        except (OSError, ValueError) as error:
            self.host.show_error(error)
            return
        QMessageBox.information(
            self,
            "Receipt preview settings saved",
            "The on-screen receipt preview details were saved. Physical printing will be "
            "available in a future release.",
        )

    def _create_encrypted_backup(self) -> None:
        prompt = SecretPrompt(
            "Create encrypted backup",
            [("key", "Backup encryption key"), ("confirm", "Confirm backup key")],
            self,
        )
        if prompt.exec() != prompt.DialogCode.Accepted:
            return
        values = prompt.values()
        key = values["key"]
        prompt.inputs["key"].clear()
        prompt.inputs["confirm"].clear()
        if len(key) < 14 or key != values["confirm"]:
            self.host.show_error(
                ValueError("Use a matching backup key with at least 14 characters.")
            )
            return
        try:
            path = self.host.call_service(
                backup_service.create_encrypted_backup,
                encryption_key=key,
            )
        except Exception as error:
            self.host.show_error(error)
            return
        QMessageBox.information(
            self,
            "Encrypted backup verified",
            f"The encrypted backup passed database and financial integrity checks:\n\n{path}\n\n"
            "Keep the encryption key separately; it cannot be recovered from this computer.",
        )
        self._refresh_backup_history()

    def _verify_encrypted_backup(self) -> None:
        item = self.backup_history.currentItem()
        selected_path = item.data(Qt.ItemDataRole.UserRole) if item is not None else None
        if not selected_path:
            selected_path, _ = QFileDialog.getOpenFileName(
                self,
                "Choose encrypted POS backup to verify",
                str(settings.backup_dir),
                "Encrypted POS backups (*.tmbak)",
            )
        if not selected_path:
            return
        prompt = SecretPrompt("Verify encrypted backup", [("key", "Backup encryption key")], self)
        if prompt.exec() != prompt.DialogCode.Accepted:
            return
        key = prompt.values()["key"]
        prompt.inputs["key"].clear()
        try:
            result = self.host.call_service(
                backup_service.verify_encrypted_backup,
                backup_path=Path(selected_path),
                encryption_key=key,
            )
        except Exception as error:
            self.host.show_error(error)
            return
        QMessageBox.information(
            self,
            "Backup verified",
            f"Backup file passed AES-GCM decryption, SQLite integrity, schema ({result.revision}), "
            f"financial chain ({result.financial_entries} rows), and audit chain "
            f"({result.audit_entries} rows) checks.\n\n{result.backup_path}",
        )

    def _restore_encrypted_backup(self) -> None:
        backup_name, _ = QFileDialog.getOpenFileName(
            self,
            "Choose encrypted POS backup",
            str(settings.backup_dir),
            "Encrypted POS backups (*.tmbak)",
        )
        if not backup_name:
            return
        suggested = settings.data_dir / "thonmarabu-restored.db"
        destination_name, _ = QFileDialog.getSaveFileName(
            self,
            "Restore to a new database file",
            str(suggested),
            "SQLite database (*.db)",
        )
        if not destination_name:
            return
        destination = Path(destination_name).expanduser().resolve()
        if destination.suffix.casefold() != ".db":
            destination = destination.with_suffix(".db")
        if destination.exists():
            self.host.show_error(
                ValueError("Restore will not overwrite an existing database. Choose an unused file name.")
            )
            return
        prompt = SecretPrompt("Unlock encrypted backup", [("key", "Backup encryption key")], self)
        if prompt.exec() != prompt.DialogCode.Accepted:
            return
        key = prompt.values()["key"]
        prompt.inputs["key"].clear()
        try:
            result = self.host.call_service(
                backup_service.restore_to_new_database,
                backup_path=Path(backup_name),
                destination_path=destination,
                encryption_key=key,
            )
        except Exception as error:
            self.host.show_error(error)
            return
        safety_note = (
            f"A verified pre-restore backup was saved at:\n{result.safety_backup_path}\n\n"
            if result.safety_backup_path
            else ""
        )
        QMessageBox.information(
            self,
            "Restore verified",
            f"The backup was restored to a new file and selected for the next launch:\n\n"
            f"{result.database_path}\n\n{safety_note}Close and reopen THONMARABU POS to use the restored database. "
            "The current database was not overwritten.",
        )

    def _save_policy(self) -> None:
        try:
            percent = Decimal(self.policy_limit.text().strip())
            scaled = percent * 100
            if scaled != scaled.to_integral_value() or not 0 <= scaled <= 10000:
                raise ValueError("Enter a maximum from 0 to 100 with up to two decimals.")
            if not self.policy_reason.text().strip():
                raise ValueError("Enter a reason for this policy change.")
        except (InvalidOperation, ValueError) as error:
            self.host.show_error(error if isinstance(error, Exception) else ValueError(str(error)))
            return
        if self.host.perform(
            billing_service.set_role_discount_limit,
            role_name=self.policy_role.currentData(),
            max_discount_basis_points=int(scaled),
            reason=self.policy_reason.text().strip(),
        ):
            self.policy_reason.clear()
            self.host.refresh_all()

    def _save_quantity(self) -> None:
        try:
            maximum = int(self.quantity_value.text())
            if not 1 <= maximum <= 999:
                raise ValueError("Line quantity maximum must be from 1 to 999.")
        except ValueError as error:
            self.host.show_error(error)
            return
        if self.host.perform(billing_service.set_max_quantity_per_line, maximum=maximum):
            self.host.refresh_all()

    def _set_pin(self) -> None:
        prompt = SecretPrompt("Set approval PIN", [("pin", "New 6-digit PIN")], self)
        prompt.inputs["pin"].setMaxLength(6)
        prompt.inputs["pin"].setAccessibleName("New six-digit approval PIN")
        if prompt.exec() != prompt.DialogCode.Accepted:
            return
        pin = prompt.values()["pin"]
        if len(pin) != 6 or not pin.isdigit():
            self.host.show_error(ValueError("Approval PIN must contain exactly six digits."))
            return
        try:
            with self.host.session_factory() as session:
                auth_service.set_pin(session, self.host.auth_session, pin=pin)
            QMessageBox.information(
                self, "PIN saved", "Your approval PIN is stored as an Argon2id hash."
            )
        except Exception as error:
            self.host.show_error(error)
