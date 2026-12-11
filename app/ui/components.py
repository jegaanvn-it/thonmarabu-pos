from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (
    QFrame,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from app.ui.theme import BRASS, COPPER, MUTED, PARCHMENT


def rupees(paise: int) -> str:
    return f"₹{paise // 100:,}.{paise % 100:02d}"


def rupees_input(paise: int) -> str:
    return f"{paise / 100:.2f}"


def parse_rupees(text: str, *, allow_zero: bool = True) -> int:
    try:
        cleaned = text.strip().lstrip("₹").strip().replace(",", "")
        amount = Decimal(cleaned)
    except (InvalidOperation, AttributeError) as error:
        raise ValueError("Enter a valid rupee amount") from error
    if not amount.is_finite() or amount < 0 or (not allow_zero and amount == 0):
        raise ValueError("Amount must be non-negative" if allow_zero else "Amount must be positive")
    paise = amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP) * 100
    if amount != amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP):
        raise ValueError("Enter no more than two decimal places")
    return int(paise)


def panel(*, inset: bool = False) -> QFrame:
    frame = QFrame()
    frame.setObjectName("inset" if inset else "panel")
    return frame


def button(
    text: str, *, accent: bool = False, danger: bool = False, positive: bool = False
) -> QPushButton:
    result = QPushButton(text)
    result.setAccessibleName(text)
    if accent:
        result.setProperty("accent", True)
    if danger:
        result.setProperty("danger", True)
    if positive:
        result.setProperty("positive", True)
    return result


def heading(title: str, eyebrow: str, description: str = "") -> QWidget:
    container = QWidget()
    layout = QVBoxLayout(container)
    layout.setContentsMargins(0, 0, 0, 8)
    layout.setSpacing(4)
    eyebrow_label = QLabel(eyebrow.upper())
    eyebrow_label.setObjectName("eyebrow")
    title_label = QLabel(title)
    title_label.setObjectName("pageTitle")
    layout.addWidget(eyebrow_label)
    layout.addWidget(title_label)
    if description:
        desc = QLabel(description)
        desc.setObjectName("muted")
        desc.setWordWrap(True)
        layout.addWidget(desc)
    return container


class FoodGlyph(QWidget):
    """Original line illustration used when no food photograph is configured."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumSize(62, 54)
        self.setMaximumSize(72, 58)
        self.setAccessibleName("Dish illustration")

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor(BRASS), 1.8))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        rect = self.rect().adjusted(10, 5, -10, -7)
        painter.drawEllipse(rect.adjusted(0, 9, 0, 4))
        painter.setPen(QPen(QColor(COPPER), 1.8))
        painter.drawArc(rect.adjusted(9, 8, -9, -1), 10 * 16, 160 * 16)
        painter.setPen(QPen(QColor(MUTED), 1.2))
        painter.drawLine(rect.left() + 4, rect.bottom() + 1, rect.right() - 4, rect.bottom() + 1)
        painter.end()


def _line_icon(name: str) -> QIcon:
    pixmap = QPixmap(24, 24)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(
        QPen(
            QColor(BRASS),
            1.7,
            Qt.PenStyle.SolidLine,
            Qt.PenCapStyle.RoundCap,
            Qt.PenJoinStyle.RoundJoin,
        )
    )
    painter.setBrush(Qt.BrushStyle.NoBrush)
    path = QPainterPath()
    if name == "home":
        path.moveTo(3, 11)
        path.lineTo(12, 3)
        path.lineTo(21, 11)
        path.moveTo(6, 10)
        path.lineTo(6, 21)
        path.lineTo(18, 21)
        path.lineTo(18, 10)
        painter.drawPath(path)
        painter.drawLine(10, 21, 10, 15)
        painter.drawLine(14, 21, 14, 15)
    elif name == "pos":
        painter.drawEllipse(5, 6, 14, 14)
        painter.drawEllipse(8, 9, 8, 8)
        painter.drawLine(3, 4, 3, 10)
        painter.drawLine(21, 4, 21, 10)
    elif name == "held":
        painter.drawEllipse(3, 3, 18, 18)
        painter.drawLine(12, 6, 12, 12)
        painter.drawLine(12, 12, 17, 14)
    elif name == "catalog":
        path.moveTo(4, 4)
        path.lineTo(10, 4)
        path.quadTo(12, 4, 12, 6)
        path.quadTo(12, 4, 14, 4)
        path.lineTo(20, 4)
        path.lineTo(20, 20)
        path.lineTo(14, 20)
        path.quadTo(12, 20, 12, 22)
        path.quadTo(12, 20, 10, 20)
        path.lineTo(4, 20)
        path.closeSubpath()
        painter.drawPath(path)
        painter.drawLine(12, 6, 12, 20)
    elif name == "shift":
        path.addRoundedRect(3, 4, 18, 17, 2, 2)
        painter.drawPath(path)
        painter.drawLine(3, 9, 21, 9)
        painter.drawLine(8, 2, 8, 6)
        painter.drawLine(16, 2, 16, 6)
        painter.drawLine(8, 13, 10, 13)
        painter.drawLine(14, 13, 16, 13)
        painter.drawLine(8, 17, 10, 17)
    elif name == "users":
        painter.drawEllipse(8, 3, 8, 8)
        path.moveTo(3, 21)
        path.cubicTo(3, 14, 7, 12, 12, 12)
        path.cubicTo(17, 12, 21, 14, 21, 21)
        path.closeSubpath()
        painter.drawPath(path)
    elif name == "reports":
        painter.drawLine(4, 20, 20, 20)
        painter.drawLine(5, 18, 5, 12)
        painter.drawLine(11, 18, 11, 6)
        painter.drawLine(17, 18, 17, 9)
        painter.drawLine(3, 4, 21, 4)
    elif name == "history":
        path.addRoundedRect(4, 3, 16, 18, 2, 2)
        painter.drawPath(path)
        painter.drawLine(8, 8, 16, 8)
        painter.drawLine(8, 12, 16, 12)
        painter.drawLine(8, 16, 13, 16)
    elif name == "audit":
        painter.drawEllipse(5, 5, 11, 11)
        painter.drawLine(14, 14, 20, 20)
        painter.drawLine(8, 10, 13, 10)
    elif name == "settings":
        painter.drawLine(4, 6, 20, 6)
        painter.drawLine(4, 12, 20, 12)
        painter.drawLine(4, 18, 20, 18)
        painter.drawEllipse(8, 4, 4, 4)
        painter.drawEllipse(14, 10, 4, 4)
        painter.drawEllipse(6, 16, 4, 4)
    elif name == "logout":
        path.addRoundedRect(3, 3, 12, 18, 1, 1)
        painter.drawPath(path)
        painter.drawLine(10, 12, 21, 12)
        painter.drawLine(17, 8, 21, 12)
        painter.drawLine(17, 16, 21, 12)
    painter.end()
    return QIcon(pixmap)


def nav_button(text: str, icon_name: str) -> QPushButton:
    result = QPushButton(text)
    result.setIcon(_line_icon(icon_name))
    result.setIconSize(QSize(20, 20))
    result.setCheckable(True)
    result.setMinimumHeight(46)
    result.setAccessibleName(text)
    result.setStyleSheet(
        "QPushButton { text-align: left; padding-left: 14px; background: transparent; border-color: transparent; }"
        "QPushButton:checked { color: #efe6d5; background: #302b22; border-left: 3px solid #c4a15d; }"
    )
    return result


def labelled_value(title: str, value: str) -> QWidget:
    card = panel(inset=True)
    layout = QVBoxLayout(card)
    layout.setContentsMargins(14, 11, 14, 11)
    small = QLabel(title.upper())
    small.setObjectName("eyebrow")
    main = QLabel(value)
    main.setWordWrap(True)
    main.setStyleSheet(f"font-size: 18px; font-weight: 700; color: {PARCHMENT};")
    layout.addWidget(small)
    layout.addWidget(main)
    return card


def inline_separator() -> QFrame:
    result = QFrame()
    result.setFrameShape(QFrame.Shape.HLine)
    result.setStyleSheet("color: #524a3a; background: #524a3a; max-height: 1px;")
    return result
