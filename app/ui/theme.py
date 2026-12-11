from __future__ import annotations

import os
from pathlib import Path

from PySide6.QtGui import QColor, QFont, QFontDatabase, QPalette
from PySide6.QtWidgets import QApplication

CHARCOAL = "#191815"
WOOD = "#24211b"
RAISED = "#302b22"
BRASS = "#c4a15d"
COPPER = "#a9653e"
PARCHMENT = "#efe6d5"
MUTED = "#b9b09f"
GREEN = "#93ae7c"
RED = "#a34e41"
LINE = "#524a3a"


def apply_theme(app: QApplication) -> None:
    app.setStyle("Fusion")
    fonts_dir = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
    for filename in ("segoeui.ttf", "georgia.ttf"):
        font_path = fonts_dir / filename
        if font_path.is_file():
            QFontDatabase.addApplicationFont(str(font_path))
    app.setFont(QFont("Segoe UI", 10))
    palette = QPalette()
    palette.setColor(QPalette.ColorRole.Window, QColor(CHARCOAL))
    palette.setColor(QPalette.ColorRole.WindowText, QColor(PARCHMENT))
    palette.setColor(QPalette.ColorRole.Base, QColor(WOOD))
    palette.setColor(QPalette.ColorRole.AlternateBase, QColor(RAISED))
    palette.setColor(QPalette.ColorRole.Text, QColor(PARCHMENT))
    palette.setColor(QPalette.ColorRole.Button, QColor(RAISED))
    palette.setColor(QPalette.ColorRole.ButtonText, QColor(PARCHMENT))
    palette.setColor(QPalette.ColorRole.Highlight, QColor(BRASS))
    palette.setColor(QPalette.ColorRole.HighlightedText, QColor(CHARCOAL))
    palette.setColor(QPalette.ColorRole.PlaceholderText, QColor(MUTED))
    app.setPalette(palette)
    app.setStyleSheet(
        f"""
        QWidget {{ color: {PARCHMENT}; }}
        QMainWindow, QDialog {{ background: {CHARCOAL}; }}
        QLabel#eyebrow {{ color: {BRASS}; font-size: 10px; font-weight: 700; letter-spacing: 2px; }}
        QLabel#pageTitle {{ color: {PARCHMENT}; font-size: 24px; font-weight: 700; }}
        QLabel#muted {{ color: {MUTED}; }}
        QFrame#panel {{ background: {WOOD}; border: 1px solid {LINE}; border-radius: 7px; }}
        QFrame#inset {{ background: {RAISED}; border: 1px solid {LINE}; border-radius: 5px; }}
        QPushButton {{ min-height: 42px; padding: 6px 14px; color: {PARCHMENT};
            background: {RAISED}; border: 1px solid {LINE}; border-radius: 4px; font-weight: 600; }}
        QPushButton:hover {{ border-color: {BRASS}; background: #393226; }}
        QPushButton:pressed {{ background: #443a2a; }}
        QPushButton:disabled {{ color: #817a6b; background: #26241f; border-color: #39352e; }}
        QPushButton[accent="true"] {{ color: {CHARCOAL}; background: {BRASS}; border-color: {BRASS}; }}
        QPushButton[accent="true"]:hover {{ background: #d4b36e; }}
        QPushButton[danger="true"] {{ background: #472b25; border-color: {RED}; }}
        QPushButton[positive="true"] {{ background: #2b3928; border-color: {GREEN}; }}
        QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QDateEdit, QPlainTextEdit {{
            min-height: 38px; padding: 4px 9px; color: {PARCHMENT}; background: #151411;
            border: 1px solid {LINE}; border-radius: 4px; selection-background-color: {BRASS};
        }}
        QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus,
        QDateEdit:focus, QPlainTextEdit:focus {{ border: 2px solid {BRASS}; }}
        QComboBox QAbstractItemView {{ background: {WOOD}; selection-background-color: {RAISED}; }}
        QTableWidget, QListWidget {{ background: {WOOD}; alternate-background-color: {RAISED};
            gridline-color: {LINE}; border: 1px solid {LINE}; selection-background-color: #55472d; }}
        QHeaderView::section {{ color: {BRASS}; background: {RAISED}; border: 0;
            border-bottom: 1px solid {LINE}; padding: 7px; font-weight: 700; }}
        QScrollBar:vertical {{ width: 12px; background: {WOOD}; }}
        QScrollBar::handle:vertical {{ background: {LINE}; min-height: 24px; border-radius: 5px; }}
        QScrollArea {{ border: 0; background: transparent; }}
        QSplitter::handle {{ background: {LINE}; }}
        QTabWidget::pane {{ border: 1px solid {LINE}; background: {WOOD}; border-radius: 5px; }}
        QTabBar::tab {{ background: {RAISED}; color: {MUTED}; border: 1px solid {LINE};
            padding: 8px 14px; margin-right: 3px; border-top-left-radius: 4px;
            border-top-right-radius: 4px; font-weight: 600; }}
        QTabBar::tab:selected {{ background: {WOOD}; color: {BRASS}; border-bottom-color: {WOOD}; }}
        QToolTip {{ color: {PARCHMENT}; background: {WOOD}; border: 1px solid {BRASS}; }}
        QCheckBox::indicator {{ width: 20px; height: 20px; }}
        *:focus {{ outline: none; }}
        """
    )
