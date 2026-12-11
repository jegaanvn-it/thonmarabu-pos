# Service-layer exceptions are converted to concise operator feedback at this UI boundary.
# ruff: noqa: BLE001

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QDateEdit,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app.services import audit_query_service
from app.ui.components import button, heading, panel
from app.ui.theme import GREEN, RED

IST = timezone(timedelta(hours=5, minutes=30), name="IST")


def _pretty_json(raw: str | None) -> str:
    if not raw:
        return "—"
    try:
        return json.dumps(json.loads(raw), indent=2, ensure_ascii=False)
    except (TypeError, ValueError):
        return raw


class AuditLogsPage(QWidget):
    def __init__(self, host) -> None:
        super().__init__()
        self.host = host
        self.entries: list[audit_query_service.AuditLogEntry] = []
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        layout.addWidget(
            heading(
                "Audit logs & integrity",
                "Tamper-evident trail",
                "Inspect user, catalog, shift, billing, refund, void and backup operations.",
            )
        )

        integrity_box = panel(inset=True)
        integrity_layout = QHBoxLayout(integrity_box)
        self.integrity_label = QLabel("Integrity status · not checked yet")
        self.integrity_label.setWordWrap(True)
        self.verify_button = button("Verify integrity chains")
        self.verify_button.clicked.connect(self.verify_chains)
        integrity_layout.addWidget(self.integrity_label, 1)
        integrity_layout.addWidget(self.verify_button)
        layout.addWidget(integrity_box)

        filters = QHBoxLayout()
        today = datetime.now(IST).date()
        self.start_date = QDateEdit()
        self.start_date.setCalendarPopup(True)
        self.start_date.setDate(today - timedelta(days=7))
        self.start_date.setAccessibleName("Audit log start date in India time")
        self.start_date.lineEdit().setAccessibleName("Audit log start date in India time")
        self.end_date = QDateEdit()
        self.end_date.setCalendarPopup(True)
        self.end_date.setDate(today)
        self.end_date.setAccessibleName("Audit log end date in India time")
        self.end_date.lineEdit().setAccessibleName("Audit log end date in India time")
        self.entity_filter = QComboBox()
        self.entity_filter.setAccessibleName("Filter audit logs by entity")
        self.entity_filter.addItem("All entities", "all")
        self.entity_filter.currentIndexChanged.connect(self._load_logs)
        self.search = QLineEdit()
        self.search.setAccessibleName("Search audit logs")
        self.search.setPlaceholderText("Search action, staff, record or reason")
        self.search.textChanged.connect(self._load_logs)
        self.refresh_button = button("Refresh", accent=True)
        self.refresh_button.clicked.connect(self.refresh)
        filters.addWidget(QLabel("From"))
        filters.addWidget(self.start_date)
        filters.addWidget(QLabel("To"))
        filters.addWidget(self.end_date)
        filters.addWidget(self.entity_filter)
        filters.addWidget(self.search, 1)
        filters.addWidget(self.refresh_button)
        layout.addLayout(filters)

        self.splitter = QSplitter(Qt.Orientation.Vertical)
        self.table = QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels(
            ["#", "Time (IST)", "Staff", "Action", "Entity", "Record", "Reason"]
        )
        self.table.setAccessibleName("Audit log entries")
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.itemSelectionChanged.connect(self._show_selected_payload)
        self.splitter.addWidget(self.table)

        details_panel = panel(inset=True)
        details_layout = QVBoxLayout(details_panel)
        details_layout.addWidget(QLabel("SELECTED ENTRY DETAILS"))
        self.payload_view = QPlainTextEdit()
        self.payload_view.setReadOnly(True)
        self.payload_view.setAccessibleName("Selected audit log entry details")
        self.payload_view.setMinimumHeight(95)
        details_layout.addWidget(self.payload_view)
        self.splitter.addWidget(details_panel)
        self.splitter.setStretchFactor(0, 7)
        self.splitter.setStretchFactor(1, 3)
        layout.addWidget(self.splitter, 1)

    def refresh(self) -> None:
        try:
            entities = self.host.call_service(audit_query_service.list_audit_entities)
        except Exception as error:
            self.host.show_error(error)
            return
        selected = self.entity_filter.currentData()
        self.entity_filter.blockSignals(True)
        self.entity_filter.clear()
        self.entity_filter.addItem("All entities", "all")
        for entity in entities:
            self.entity_filter.addItem(entity, entity)
        if selected is not None:
            idx = self.entity_filter.findData(selected)
            if idx >= 0:
                self.entity_filter.setCurrentIndex(idx)
        self.entity_filter.blockSignals(False)
        self._load_logs()
        self.verify_chains()

    def _load_logs(self, *_args) -> None:
        if not hasattr(self, "table"):
            return
        try:
            self.entries = self.host.call_service(
                audit_query_service.list_audit_logs,
                start_date=self.start_date.date().toPython(),
                end_date=self.end_date.date().toPython(),
                entity=self.entity_filter.currentData(),
                query=self.search.text(),
                limit=250,
            )
        except Exception as error:
            self.host.show_error(error)
            return
        self.table.setRowCount(len(self.entries))
        for row, entry in enumerate(self.entries):
            values = (
                str(entry.id),
                entry.created_at.astimezone(IST).strftime("%d %b %Y %H:%M:%S"),
                f"{entry.actor_name} ({entry.actor_code})",
                entry.action,
                entry.entity,
                entry.entity_id or "—",
                entry.reason or "—",
            )
            for col, value in enumerate(values):
                self.table.setItem(row, col, QTableWidgetItem(value))
        self.table.resizeColumnsToContents()
        if self.entries:
            self.table.selectRow(0)
        else:
            self.payload_view.setPlainText("No audit entries match the current filter.")

    def _show_selected_payload(self) -> None:
        row = self.table.currentRow()
        if not 0 <= row < len(self.entries):
            return
        entry = self.entries[row]
        self.payload_view.setPlainText(
            f"Action: {entry.action}  |  Entity: {entry.entity} ({entry.entity_id or '—'})\n"
            f"Staff: {entry.actor_name} ({entry.actor_code})\n"
            f"Reason: {entry.reason or '—'}\n\n"
            f"Old value:\n{_pretty_json(entry.old_value)}\n\n"
            f"New value:\n{_pretty_json(entry.new_value)}"
        )

    def verify_chains(self) -> None:
        try:
            status = self.host.call_service(audit_query_service.get_integrity_status)
        except Exception as error:
            self.host.show_error(error)
            return
        audit_text = (
            f"Audit chain: OK ({status.audit_row_count} entries)"
            if status.audit_chain_ok
            else f"Audit chain: FAILED at row {status.audit_failure_row_id}"
        )
        financial_text = (
            f"Financial chain: OK ({status.financial_row_count} entries)"
            if status.financial_chain_ok
            else f"Financial chain: FAILED at row {status.financial_failure_row_id} ({status.financial_failure_reason})"
        )
        all_ok = status.audit_chain_ok and status.financial_chain_ok
        self.integrity_label.setText(f"{audit_text}   ·   {financial_text}")
        self.integrity_label.setStyleSheet(f"color:{GREEN if all_ok else RED};font-weight:700;")
