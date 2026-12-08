"""Minimal black/grey/white/red design tokens, QSS theme, and SVG icon helpers."""

from __future__ import annotations

from string import Template

from PySide6.QtCore import QByteArray, QSize
from PySide6.QtGui import QColor, QIcon, QPainter, QPalette, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QApplication

TOKENS: dict[str, str] = {
    "bg": "#0F0F10",
    "surface": "#1A1A1C",
    "surface2": "#242427",
    "surface_dark": "#141416",
    "border": "#2E2E32",
    "text": "#FFFFFF",
    "text2": "#A0A0A8",
    "text3": "#6B6B72",
    "rec": "#E53935",
    "rec_hover": "#FF4D4D",
    "rec_press": "#C62828",
}

QSS_TEMPLATE = Template("""
* {
    font-family: "Segoe UI", "Microsoft YaHei UI", "PingFang SC", "Noto Sans CJK SC", sans-serif;
    font-size: 13px;
}
QMainWindow, QWidget {
    background: $bg;
    color: $text;
}
QFrame[role="card"] {
    background: $surface;
    border: 1px solid $border;
    border-radius: 10px;
}
QFrame[role="divider"] {
    background: $border;
    max-height: 1px;
    min-height: 1px;
}
QLabel {
    background: transparent;
}
QLabel[role="title"] {
    font-size: 14px;
    font-weight: 600;
}
QLabel[role="secondary"] {
    color: $text2;
    font-size: 12px;
}
QLabel[role="muted"] {
    color: $text3;
    font-size: 12px;
}
QLabel[role="mono"] {
    font-family: "Cascadia Mono", "Consolas", monospace;
    font-size: 12px;
    color: $text;
}
QLabel[role="badge"] {
    background: $text;
    color: $bg;
    border-radius: 4px;
    font-family: "Cascadia Mono", "Consolas", monospace;
    font-size: 11px;
    font-weight: 600;
    padding: 0px 4px;
    min-width: 18px;
    max-width: 24px;
    min-height: 18px;
    max-height: 18px;
}
QLabel[role="custom_tag"] {
    background: $surface2;
    color: $text;
    border: 1px solid $border;
    border-radius: 4px;
    font-size: 11px;
    padding: 1px 6px;
}

QPushButton {
    background: $surface2;
    color: $text;
    border: 1px solid $border;
    border-radius: 6px;
    padding: 6px 12px;
    min-height: 20px;
}
QPushButton:hover {
    border-color: $text3;
}
QPushButton:pressed {
    background: $border;
}
QPushButton:disabled {
    color: $text3;
    border-color: $surface2;
}
QPushButton[variant="primary"] {
    background: $text;
    color: $bg;
    border-color: $text;
    font-weight: 600;
}
QPushButton[variant="primary"]:hover {
    background: #EAEAEF;
}
QPushButton[variant="ghost"] {
    background: transparent;
    border: 1px solid transparent;
    color: $text2;
    padding: 4px 8px;
}
QPushButton[variant="ghost"]:hover {
    color: $text;
    background: $surface2;
}
QPushButton[variant="rec"] {
    background: $rec;
    border: 3px solid rgba(255, 255, 255, 0.16);
    border-radius: 32px;
    min-width: 58px;
    max-width: 58px;
    min-height: 58px;
    max-height: 58px;
    padding: 0px;
}
QPushButton[variant="rec"]:hover {
    background: $rec_hover;
}
QPushButton[variant="rec"]:pressed {
    background: $rec_press;
}
QPushButton[variant="rec"]:disabled {
    background: $text3;
    border-color: transparent;
}

/* Segmented 1..5 quality bar */
QPushButton[segment="mid"], QPushButton[segment="first"], QPushButton[segment="last"] {
    background: $surface2;
    color: $text2;
    border: 1px solid $border;
    border-radius: 0px;
    font-family: "Cascadia Mono", "Consolas", monospace;
    padding: 6px 0px;
    min-width: 40px;
}
QPushButton[segment="first"] {
    border-top-left-radius: 6px;
    border-bottom-left-radius: 6px;
}
QPushButton[segment="last"] {
    border-top-right-radius: 6px;
    border-bottom-right-radius: 6px;
}
QPushButton[segment="mid"]:checked,
QPushButton[segment="first"]:checked,
QPushButton[segment="last"]:checked {
    background: $text;
    color: $bg;
    border-color: $text;
    font-weight: 600;
}
QPushButton[custom_dim="true"]:checked {
    background: $surface2;
    color: $text;
    border-color: $text2;
}

QLineEdit, QSpinBox, QComboBox {
    background: $surface2;
    color: $text;
    border: 1px solid $border;
    border-radius: 6px;
    padding: 4px 8px;
    selection-background-color: $text3;
}
QSpinBox {
    font-family: "Cascadia Mono", "Consolas", monospace;
    font-size: 12px;
    padding: 3px 4px;
}
QLineEdit:focus, QSpinBox:focus, QComboBox:focus {
    border-color: $text2;
}
QComboBox::drop-down {
    border: none;
    width: 20px;
}
QComboBox QAbstractItemView {
    background: $surface;
    color: $text;
    border: 1px solid $border;
    selection-background-color: $surface2;
}
QCheckBox {
    spacing: 8px;
    color: $text2;
    background: transparent;
}
QCheckBox::indicator {
    width: 16px;
    height: 16px;
    border-radius: 4px;
    border: 1px solid $border;
    background: $surface2;
}
QCheckBox::indicator:checked {
    background: $text;
    border-color: $text;
}
QTabWidget::pane {
    border: 1px solid $border;
    border-top: none;
    background: $surface;
    border-bottom-left-radius: 8px;
    border-bottom-right-radius: 8px;
}
QTabBar::tab {
    background: $surface_dark;
    color: $text2;
    padding: 7px 10px;
    border-bottom: 2px solid transparent;
    font-size: 12px;
}
QTabBar::tab:selected {
    color: $text;
    border-bottom: 2px solid $text;
    font-weight: 600;
}
QSlider::groove:horizontal {
    height: 4px;
    background: $border;
    border-radius: 2px;
}
QSlider::handle:horizontal {
    background: $text;
    width: 14px;
    height: 14px;
    margin: -5px 0;
    border-radius: 7px;
}
QScrollArea {
    background: transparent;
    border: none;
}
QScrollBar:vertical {
    background: transparent;
    width: 7px;
}
QScrollBar::handle:vertical {
    background: $border;
    border-radius: 3px;
    min-height: 24px;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0px;
}
QMenu {
    background: $surface;
    color: $text;
    border: 1px solid $border;
    border-radius: 8px;
    padding: 4px;
}
QMenu::item {
    padding: 6px 14px;
    border-radius: 5px;
}
QMenu::item:selected {
    background: $surface2;
}
QToolTip {
    background: $surface2;
    color: $text;
    border: 1px solid $border;
    padding: 4px 8px;
}
""")

# Minimal monochrome SVG icons (Lucide geometry, 24x24 viewBox)
_SVG_PATHS: dict[str, str] = {
    "crop": '<path d="M6 2v14a2 2 0 0 0 2 2h14"/><path d="M18 22V8a2 2 0 0 0-2-2H2"/>',
    "grid": '<rect x="3" y="3" width="18" height="18" rx="2"/><path d="M12 3v18M3 12h18"/>',
    "volume": '<path d="M11 5 6 9H2v6h4l5 4z"/><path d="M15.5 8.5a5 5 0 0 1 0 7"/>',
    "mic": (
        '<path d="M12 2a3 3 0 0 0-3 3v7a3 3 0 0 0 6 0V5a3 3 0 0 0-3-3z"/>'
        '<path d="M19 10v2a7 7 0 0 1-14 0v-2"/><path d="M12 19v3"/>'
    ),
    "refresh": (
        '<path d="M3 12a9 9 0 0 1 15-6.7L21 8"/><path d="M21 3v5h-5"/>'
        '<path d="M21 12a9 9 0 0 1-15 6.7L3 16"/><path d="M3 21v-5h5"/>'
    ),
    "folder": (
        '<path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>'
    ),
    "x": '<path d="M18 6 6 18M6 6l12 12"/>',
    "frame": '<rect x="3" y="3" width="18" height="18" rx="2" stroke-dasharray="4 3"/>',
    "stop": '<rect x="6" y="6" width="12" height="12" rx="2" fill="currentColor" stroke="none"/>',
    "chevron": '<path d="m9 18 6-6-6-6"/>',
}


def make_icon(name: str, color: str = "#FFFFFF", size: int = 16) -> QIcon:
    body = _SVG_PATHS.get(name, "")
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" '
        'fill="none" stroke="currentColor" stroke-width="1.8" '
        'stroke-linecap="round" stroke-linejoin="round">'
        f"{body}</svg>"
    ).replace("currentColor", color)
    renderer = QSvgRenderer(QByteArray(svg.encode("utf-8")))
    pm = QPixmap(QSize(size, size))
    pm.fill(QColor(0, 0, 0, 0))
    painter = QPainter(pm)
    renderer.render(painter)
    painter.end()
    return QIcon(pm)


def apply_theme(app: QApplication) -> None:
    app.setStyle("Fusion")
    pal = QPalette()
    for role, key in [
        (QPalette.ColorRole.Window, "bg"),
        (QPalette.ColorRole.Base, "surface2"),
        (QPalette.ColorRole.AlternateBase, "surface"),
        (QPalette.ColorRole.Button, "surface2"),
        (QPalette.ColorRole.Text, "text"),
        (QPalette.ColorRole.WindowText, "text"),
        (QPalette.ColorRole.ButtonText, "text"),
        (QPalette.ColorRole.Highlight, "text3"),
        (QPalette.ColorRole.PlaceholderText, "text3"),
    ]:
        pal.setColor(role, QColor(TOKENS[key]))
    app.setPalette(pal)
    app.setStyleSheet(QSS_TEMPLATE.substitute(TOKENS))
