from __future__ import annotations

import sys
from dataclasses import dataclass
from math import ceil

from PySide6.QtCore import QMarginsF, QRectF, QSizeF, QThread, Signal
from PySide6.QtGui import (
    QFont,
    QImage,
    QPageLayout,
    QPageSize,
    QPainter,
    QTextDocument,
)
from PySide6.QtPrintSupport import QPrinter, QPrinterInfo

THERMAL_RENDER_DPI = 203


@dataclass(frozen=True, slots=True)
class PrinterStatus:
    available: bool
    message: str
    location: str = ""


def available_printer_names() -> list[str]:
    return sorted(info.printerName() for info in QPrinterInfo.availablePrinters())


def _printer_info(printer_name: str) -> QPrinterInfo:
    return next(
        (
            info
            for info in QPrinterInfo.availablePrinters()
            if info.printerName() == printer_name
        ),
        QPrinterInfo(),
    )


def inspect_printer(printer_name: str) -> PrinterStatus:
    normalized = printer_name.strip()
    if not normalized:
        return PrinterStatus(False, "Select an installed Windows printer.")
    info = _printer_info(normalized)
    if info.isNull():
        return PrinterStatus(
            False,
            "This printer is not installed or is disconnected. Install its Windows driver, then refresh the list.",
        )
    state = info.state()
    if state == QPrinter.PrinterState.Error:
        return PrinterStatus(
            False,
            "Windows reports a printer error. Check the device, paper and Windows printer queue.",
            info.location(),
        )
    if state == QPrinter.PrinterState.Aborted:
        return PrinterStatus(False, "The printer queue reports an aborted job.", info.location())
    return PrinterStatus(
        True,
        f"Installed · {state.name}. Paper and out-of-paper sensors depend on the printer driver.",
        info.location(),
    )


def rasterize_receipt(
    html: str,
    *,
    paper_width_mm: int,
    font_family: str,
) -> QImage:
    if paper_width_mm not in {58, 80}:
        raise ValueError("Receipt paper width must be 58 mm or 80 mm.")
    if not font_family.strip():
        raise ValueError("Select a receipt font.")
    pixels_per_mm = THERMAL_RENDER_DPI / 25.4
    width = round(paper_width_mm * pixels_per_mm)
    # Leave a 5 mm border on each side so an 80 mm roll fits common ~72 mm print heads.
    margin = round(5 * pixels_per_mm)
    document = QTextDocument()
    font = QFont(font_family)
    font.setPointSizeF(9)
    document.setDefaultFont(font)
    document.setDocumentMargin(0)
    document.setHtml(html)
    document.setTextWidth(width - 2 * margin)
    document.adjustSize()
    height = max(round(90 * pixels_per_mm), ceil(document.size().height()) + 2 * margin)
    image = QImage(width, height, QImage.Format.Format_RGB32)
    image.setDotsPerMeterX(round(THERMAL_RENDER_DPI / 0.0254))
    image.setDotsPerMeterY(round(THERMAL_RENDER_DPI / 0.0254))
    image.fill(0xFFFFFFFF)
    painter = QPainter(image)
    try:
        document.drawContents(painter, QRectF(margin, margin, width - 2 * margin, height - 2 * margin))
    finally:
        painter.end()
    return image


def configured_printer(
    printer_name: str,
    *,
    paper_width_mm: int,
    paper_height_mm: float,
) -> QPrinter:
    if paper_width_mm not in {58, 80}:
        raise ValueError("Receipt paper width must be 58 mm or 80 mm.")
    page_size = QPageSize(
        QSizeF(paper_width_mm, paper_height_mm),
        QPageSize.Unit.Millimeter,
        f"THONMARABU {paper_width_mm} mm receipt",
        QPageSize.SizeMatchPolicy.ExactMatch,
    )
    printer = QPrinter(QPrinter.PrinterMode.HighResolution)
    printer.setPrinterName(printer_name)
    if not printer.isValid():
        raise RuntimeError("Windows could not open the selected printer queue.")
    layout = QPageLayout(
        page_size,
        QPageLayout.Orientation.Portrait,
        QMarginsF(),
        QPageLayout.Unit.Millimeter,
    )
    if not printer.setPageLayout(layout):
        raise RuntimeError(
            f"The printer driver did not accept a {paper_width_mm} mm custom roll size. "
            "Open Windows Printer Preferences and enable the matching receipt paper size."
        )
    printer.setResolution(THERMAL_RENDER_DPI)
    printer.setFullPage(True)
    return printer


class PrinterJobThread(QThread):
    sent_to_queue = Signal(str)
    failed = Signal(str)

    def __init__(
        self,
        *,
        printer_name: str,
        paper_width_mm: int,
        font_family: str,
        receipt_html: str,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.printer_name = printer_name
        self.paper_width_mm = paper_width_mm
        self.font_family = font_family
        self.html = receipt_html

    def run(self) -> None:
        co_initialized = False
        try:
            if sys.platform == "win32":
                import ctypes

                result = ctypes.OleDLL("ole32").CoInitializeEx(None, 2)
                if result not in {0, 1}:
                    raise RuntimeError(
                        f"Windows could not prepare the printer worker (COM result 0x{result & 0xFFFFFFFF:08X})."
                    )
                co_initialized = True
            image = rasterize_receipt(
                self.html,
                paper_width_mm=self.paper_width_mm,
                font_family=self.font_family,
            )
            pixels_per_mm = THERMAL_RENDER_DPI / 25.4
            height_mm = image.height() / pixels_per_mm
            printer = configured_printer(
                self.printer_name,
                paper_width_mm=self.paper_width_mm,
                paper_height_mm=height_mm,
            )
            painter = QPainter()
            if not painter.begin(printer):
                raise RuntimeError("Windows could not start the print job. Check printer status and queue.")
            page_width_points = self.paper_width_mm * 72 / 25.4
            page_height_points = height_mm * 72 / 25.4
            try:
                painter.drawImage(QRectF(0, 0, page_width_points, page_height_points), image)
            finally:
                painter.end()
            if printer.printerState() in {
                QPrinter.PrinterState.Error,
                QPrinter.PrinterState.Aborted,
            }:
                raise RuntimeError(
                    "Windows reported a printer error. Check the queue, paper and printer connection. "
                    "The print attempt was recorded so a retry will be marked as a reprint."
                )
            self.sent_to_queue.emit(
                "The draft print job was sent to the Windows printer queue. "
                "Check the queue for device status."
            )
        except Exception as error:  # noqa: BLE001 - translate printer backend errors to a UI signal.
            self.failed.emit(str(error))
        finally:
            if co_initialized:
                import ctypes

                ctypes.OleDLL("ole32").CoUninitialize()


def printer_info_details(printer_name: str) -> tuple[str, str, str]:
    status = inspect_printer(printer_name)
    info = _printer_info(printer_name) if printer_name.strip() else QPrinterInfo()
    description = info.description() if not info.isNull() else ""
    return status.message, status.location, description
