# Service-layer exceptions are surfaced cleanly to the operator at this UI boundary.
# ruff: noqa: BLE001

from __future__ import annotations

from uuid import uuid4

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QLineEdit,
    QScrollArea,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from app import models
from app.printing.printer_settings import PrinterSettings
from app.printing.receipt import receipt_html
from app.services import refund_service
from app.ui.components import button, parse_rupees, rupees_input
from app.ui.dialogs import ReasonPrompt, fit_dialog_to_screen


def show_receipt_preview(
    parent: QWidget,
    receipt,
    *,
    title: str,
    accessible_name: str,
    settings: PrinterSettings,
) -> None:
    preview = QDialog(parent)
    preview.setWindowTitle(title)
    screen = parent.screen()
    available = screen.availableGeometry() if screen is not None else None
    max_width = max(320, available.width() - 32) if available is not None else 560
    max_height = max(280, available.height() - 32) if available is not None else 720
    preview.resize(min(560, max_width), min(720, max_height))
    preview.setMinimumSize(min(320, max_width), min(280, max_height))

    layout = QVBoxLayout(preview)
    notice = QLabel(
        "On-screen receipt preview · Physical printing will be available in a future release."
    )
    notice.setWordWrap(True)
    notice.setAccessibleName("Physical printing availability notice")
    notice.setObjectName("muted")
    layout.addWidget(notice)
    browser = QTextBrowser()
    browser.setAccessibleName(accessible_name)
    browser.setOpenExternalLinks(False)
    browser.setStyleSheet("QTextBrowser { background:#fffdf8; color:#191815; padding:12px; }")
    browser.setHtml(
        receipt_html(
            receipt,
            paper_width_mm=settings.paper_width_mm,
            font_family=settings.font_family,
            restaurant_name=settings.restaurant_name,
            restaurant_subtitle=settings.restaurant_subtitle,
            restaurant_address=settings.restaurant_address,
            restaurant_phone=settings.restaurant_phone,
        )
    )
    receipt_width = round(settings.paper_width_mm * 96 / 25.4) + 46
    browser.setFixedWidth(min(receipt_width, max(240, max_width - 40)))
    layout.addWidget(browser, 1, Qt.AlignmentFlag.AlignHCenter)
    close_button = button("Close", accent=True)
    close_button.clicked.connect(preview.accept)
    layout.addWidget(close_button)
    preview.exec()


def prompt_record_refund(
    parent: QWidget,
    host,
    invoice: models.Invoice,
    *,
    default_amount_paise: int | None = None,
) -> bool:
    dialog = QDialog(parent)
    dialog.setWindowTitle(f"Refund {invoice.invoice_number}")
    fit_dialog_to_screen(dialog, 440, 340)
    outer = QVBoxLayout(dialog)
    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    body = QWidget()
    form = QFormLayout(body)
    initial_paise = (
        invoice.final_total_paise if default_amount_paise is None else default_amount_paise
    )
    amount = QLineEdit(rupees_input(initial_paise))
    amount.setAccessibleName("Refund amount in rupees")
    amount.setPlaceholderText("0.00")
    method = QComboBox()
    method.setAccessibleName("Refund payout method")
    method.addItems(["cash", "upi", "card"])
    reference = QLineEdit()
    reference.setAccessibleName("Refund reference")
    reference.setPlaceholderText("Optional UPI/card reference")
    reason = QLineEdit()
    reason.setAccessibleName("Refund reason")
    reason.setPlaceholderText("Required reason")
    form.addRow("Amount (₹)", amount)
    form.addRow("Payout method", method)
    form.addRow("Reference", reference)
    form.addRow("Reason", reason)
    scroll.setWidget(body)
    outer.addWidget(scroll, 1)
    actions = QDialogButtonBox(
        QDialogButtonBox.StandardButton.Cancel | QDialogButtonBox.StandardButton.Ok
    )
    actions.button(QDialogButtonBox.StandardButton.Ok).setText("Record refund")
    outer.addWidget(actions)

    recorded = False

    def save_refund(clicked) -> None:
        nonlocal recorded
        if actions.standardButton(clicked) == QDialogButtonBox.StandardButton.Cancel:
            dialog.reject()
            return
        try:
            amount_paise = parse_rupees(amount.text(), allow_zero=False)
            host.call_service(
                refund_service.record_refund,
                invoice_id=invoice.id,
                amount_paise=amount_paise,
                method=method.currentText(),
                reason=reason.text(),
                reference=reference.text() or None,
                idempotency_key=str(uuid4()),
            )
        except Exception as error:
            host.show_error(error)
            return
        recorded = True
        dialog.accept()

    actions.clicked.connect(save_refund)
    dialog.exec()
    return recorded


def prompt_request_void(parent: QWidget, host, invoice: models.Invoice) -> bool:
    prompt = ReasonPrompt("Request a void", "Reason for requesting this sale cancellation", parent)
    if prompt.exec() != prompt.DialogCode.Accepted:
        return False
    return host.perform(
        refund_service.request_cancellation,
        invoice_id=invoice.id,
        reason=prompt.reason(),
    )
