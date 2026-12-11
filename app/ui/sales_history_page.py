# Service-layer exceptions are converted to concise operator feedback at this UI boundary.
# ruff: noqa: BLE001

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDateEdit,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QScrollArea,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app import models
from app.printing.printer_settings import load_printer_settings
from app.services import receipt_service, sales_report_service
from app.ui.components import button, heading, panel, rupees
from app.ui.receipt_preview import (
    prompt_record_refund,
    prompt_request_void,
    show_receipt_preview,
)
from app.ui.theme import PARCHMENT

IST = timezone(timedelta(hours=5, minutes=30), name="IST")


class SalesHistoryPage(QWidget):
    def __init__(self, host) -> None:
        super().__init__()
        self.host = host
        self.invoices: list[models.Invoice] = []
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        layout.addWidget(
            heading(
                "Sales history",
                "Completed transactions",
                "Search finalized bills, inspect line/payment/refund details, preview receipts, and initiate refunds or voids.",
            )
        )

        filters = QHBoxLayout()
        today = datetime.now(IST).date()
        self.start_date = QDateEdit()
        self.start_date.setCalendarPopup(True)
        self.start_date.setDate(today)
        self.start_date.setAccessibleName("Sales history start date in India time")
        self.start_date.lineEdit().setAccessibleName("Sales history start date in India time")
        self.end_date = QDateEdit()
        self.end_date.setCalendarPopup(True)
        self.end_date.setDate(today)
        self.end_date.setAccessibleName("Sales history end date in India time")
        self.end_date.lineEdit().setAccessibleName("Sales history end date in India time")
        self.search = QLineEdit()
        self.search.setAccessibleName("Search completed sales")
        self.search.setPlaceholderText("Receipt #, token, cashier, method or reference")
        self.search.textChanged.connect(self.refresh)
        self.refresh_button = button("Refresh", accent=True)
        self.refresh_button.clicked.connect(self.refresh)
        filters.addWidget(QLabel("From"))
        filters.addWidget(self.start_date)
        filters.addWidget(QLabel("To"))
        filters.addWidget(self.end_date)
        filters.addWidget(self.search, 1)
        filters.addWidget(self.refresh_button)
        layout.addLayout(filters)

        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        left = panel()
        left_layout = QVBoxLayout(left)
        left_layout.addWidget(QLabel("COMPLETED BILLS"))
        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(
            ["Receipt #", "Date / time", "Type", "Cashier", "Status", "Total"]
        )
        self.table.setAccessibleName("Completed sales transactions")
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.itemSelectionChanged.connect(self._load_selected_details)
        left_layout.addWidget(self.table, 1)
        self.splitter.addWidget(left)

        right = panel(inset=True)
        right_outer = QVBoxLayout(right)
        right_outer.addWidget(QLabel("TRANSACTION DETAILS"))
        detail_scroll = QScrollArea()
        detail_scroll.setWidgetResizable(True)
        detail_body = QWidget()
        detail_layout = QVBoxLayout(detail_body)
        detail_layout.setContentsMargins(2, 2, 6, 2)
        detail_layout.setSpacing(8)
        self.detail_summary = QLabel("Select a completed sale to inspect its full bill details.")
        self.detail_summary.setWordWrap(True)
        self.detail_summary.setStyleSheet(f"color:{PARCHMENT};")
        detail_layout.addWidget(self.detail_summary)

        detail_layout.addWidget(QLabel("ITEMS"))
        self.items_table = QTableWidget(0, 4)
        self.items_table.setHorizontalHeaderLabels(["Dish", "Qty", "Rate", "Total"])
        self.items_table.setAccessibleName("Selected transaction items")
        self.items_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.items_table.setMinimumHeight(110)
        detail_layout.addWidget(self.items_table)

        detail_layout.addWidget(QLabel("PAYMENTS"))
        self.payments_table = QTableWidget(0, 5)
        self.payments_table.setHorizontalHeaderLabels(
            ["Method", "Applied", "Tendered", "Change", "Reference"]
        )
        self.payments_table.setAccessibleName("Selected transaction payments")
        self.payments_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.payments_table.setMinimumHeight(86)
        detail_layout.addWidget(self.payments_table)

        detail_layout.addWidget(QLabel("REFUNDS AND VOID HISTORY"))
        self.corrections_table = QTableWidget(0, 4)
        self.corrections_table.setHorizontalHeaderLabels(["Event", "Amount / state", "By", "Reason"])
        self.corrections_table.setAccessibleName("Selected transaction refunds and voids")
        self.corrections_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.corrections_table.setMinimumHeight(86)
        detail_layout.addWidget(self.corrections_table)
        detail_layout.addStretch(1)

        detail_scroll.setWidget(detail_body)
        right_outer.addWidget(detail_scroll, 1)
        self.splitter.addWidget(right)
        self.splitter.setStretchFactor(0, 5)
        self.splitter.setStretchFactor(1, 5)
        layout.addWidget(self.splitter, 1)

        actions = QHBoxLayout()
        self.preview_button = button("Preview sales receipt", accent=True)
        self.refund_button = button("Record refund")
        self.void_button = button("Request void", danger=True)
        self.preview_button.clicked.connect(self.preview_receipt)
        self.refund_button.clicked.connect(self.record_refund)
        self.void_button.clicked.connect(self.request_void)
        for widget in (self.preview_button, self.refund_button, self.void_button):
            actions.addWidget(widget)
        layout.addLayout(actions)
        self._update_actions(None)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if hasattr(self, "splitter"):
            self.splitter.setOrientation(
                Qt.Orientation.Vertical if self.width() < 860 else Qt.Orientation.Horizontal
            )

    def refresh(self, _change=None) -> None:
        try:
            start = self.start_date.date().toPython()
            end = self.end_date.date().toPython()
            self.invoices = self.host.call_service(
                sales_report_service.list_sales,
                start_date=start,
                end_date=end,
                search=self.search.text(),
            )
        except Exception as error:
            self.host.show_error(error)
            return
        self.table.setRowCount(len(self.invoices))
        for row, invoice in enumerate(self.invoices):
            refunded = sum(refund.amount_paise for refund in invoice.refunds)
            if refunded >= invoice.final_total_paise and invoice.final_total_paise > 0:
                status = "Refunded / voided"
            elif refunded > 0:
                status = f"Refunded ({rupees(refunded)})"
            else:
                status = "Completed"
            values = (
                invoice.invoice_number,
                invoice.finalized_at.astimezone(IST).strftime("%d %b %Y %I:%M %p"),
                invoice.bill_type.title(),
                invoice.finalizer.name,
                status,
                rupees(invoice.final_total_paise),
            )
            for col, value in enumerate(values):
                cell = QTableWidgetItem(value)
                if col == 0:
                    cell.setData(Qt.ItemDataRole.UserRole, invoice.id)
                self.table.setItem(row, col, cell)
        self.table.resizeColumnsToContents()
        if self.invoices:
            self.table.selectRow(0)
        else:
            self._clear_details()

    def _selected_invoice(self) -> models.Invoice | None:
        row = self.table.currentRow()
        return self.invoices[row] if 0 <= row < len(self.invoices) else None

    def _clear_details(self) -> None:
        self.detail_summary.setText("No completed transaction selected.")
        self.items_table.setRowCount(0)
        self.payments_table.setRowCount(0)
        self.corrections_table.setRowCount(0)
        self._update_actions(None)

    def _load_selected_details(self) -> None:
        invoice = self._selected_invoice()
        if invoice is None:
            self._clear_details()
            return
        try:
            details = self.host.call_service(
                sales_report_service.get_invoice_details,
                invoice_id=invoice.id,
            )
        except Exception as error:
            self.host.show_error(error)
            self._clear_details()
            return
        inv = details["invoice"]
        status_note = "VOIDED" if details["is_voided"] else "COMPLETED"
        self.detail_summary.setText(
            f"<b>{inv.invoice_number}</b> · Token #{inv.daily_token} · {inv.bill_type.title()} · {status_note}<br>"
            f"Finalized: {inv.finalized_at.astimezone(IST):%d %b %Y %I:%M %p IST} by {details['finalizer_name']}<br>"
            f"Subtotal: {rupees(inv.subtotal_paise)}  |  Discount: {rupees(inv.discount_paise)}  |  "
            f"Total: <b>{rupees(inv.final_total_paise)}</b><br>"
            f"Refunded: {rupees(details['refunded_total_paise'])}  |  "
            f"Remaining refundable: {rupees(details['remaining_refundable_paise'])}"
        )
        items = details["items"]
        self.items_table.setRowCount(len(items))
        for row, item in enumerate(items):
            for col, value in enumerate(
                (
                    f"{item.product_code_snapshot} · {item.product_name_snapshot}",
                    str(item.quantity),
                    rupees(item.unit_price_paise),
                    rupees(item.line_total_paise),
                )
            ):
                self.items_table.setItem(row, col, QTableWidgetItem(value))
        self.items_table.resizeColumnsToContents()

        payments = details["payments"]
        self.payments_table.setRowCount(len(payments))
        for row, payment in enumerate(payments):
            for col, value in enumerate(
                (
                    payment.method.upper(),
                    rupees(payment.amount_paise),
                    rupees(payment.tendered_paise) if payment.tendered_paise is not None else "—",
                    rupees(payment.change_paise),
                    payment.reference or "—",
                )
            ):
                self.payments_table.setItem(row, col, QTableWidgetItem(value))
        self.payments_table.resizeColumnsToContents()

        corrections: list[tuple[str, str, str, str]] = []
        for refund in details["refunds"]:
            corrections.append(
                (
                    f"Refund ({refund['method'].upper()})",
                    rupees(refund["amount_paise"]),
                    refund["actor_name"],
                    refund["reason"],
                )
            )
        for req in details["cancellations"]:
            who = req["decided_by"] or req["requested_by"]
            corrections.append(
                ("Void request", req["status"].title(), who, req["reason"])
            )
        self.corrections_table.setRowCount(len(corrections))
        for row, values in enumerate(corrections):
            for col, value in enumerate(values):
                self.corrections_table.setItem(row, col, QTableWidgetItem(value))
        self.corrections_table.resizeColumnsToContents()
        self._update_actions(details)

    def _update_actions(self, details: dict | None) -> None:
        selected = self._selected_invoice()
        has_selection = selected is not None and details is not None
        remaining = details["remaining_refundable_paise"] if details is not None else 0
        is_voided = details["is_voided"] if details is not None else False
        has_refunds = bool(details["refunds"]) if details is not None else False
        self.preview_button.setEnabled(has_selection and self.host.can_reprint_bill)
        self.refund_button.setEnabled(
            has_selection
            and not is_voided
            and remaining > 0
            and "refund.record" in self.host._permissions
        )
        self.void_button.setEnabled(
            has_selection
            and not is_voided
            and not has_refunds
            and "cancellation.request" in self.host._permissions
        )

    def preview_receipt(self) -> None:
        invoice = self._selected_invoice()
        if invoice is None:
            return
        try:
            printer_settings = load_printer_settings()
            preview = self.host.call_service(
                receipt_service.preview_invoice_print,
                invoice_id=invoice.id,
            )
        except Exception as error:
            self.host.show_error(error)
            return
        show_receipt_preview(
            self,
            preview,
            title="Sales receipt preview",
            accessible_name="Completed sales receipt preview",
            settings=printer_settings,
        )

    def record_refund(self) -> None:
        invoice = self._selected_invoice()
        if invoice is None:
            return
        details = self.host.call_service(
            sales_report_service.get_invoice_details, invoice_id=invoice.id
        )
        if prompt_record_refund(
            self,
            self.host,
            invoice,
            default_amount_paise=details["remaining_refundable_paise"],
        ):
            self.host.refresh_all()

    def request_void(self) -> None:
        invoice = self._selected_invoice()
        if invoice is None:
            return
        if prompt_request_void(self, self.host, invoice):
            self.host.refresh_all()
