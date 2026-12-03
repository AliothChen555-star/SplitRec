"""Frameless, draggable, capture-excluded floating mini bar shown while recording."""

from __future__ import annotations

from PySide6.QtCore import QPoint, Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QWidget

from splitrec.platform.win.capture_exclude import WinCaptureExcluder
from splitrec.ui.theme import make_icon


class MiniBar(QWidget):
    """Compact always-on-top recording bar: timer + region count + peek borders + stop."""

    stop_requested = Signal()
    peek_borders_requested = Signal()

    def __init__(self, excluder: WinCaptureExcluder | None = None) -> None:
        super().__init__(
            None,
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool,
        )
        self.setObjectName("mini_bar")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self._excluder = excluder or WinCaptureExcluder()
        self._drag_offset: QPoint | None = None

        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        pill = QFrame(self)
        pill.setObjectName("mini_bar_pill")
        pill.setStyleSheet(
            "QFrame#mini_bar_pill { background: rgba(15, 15, 16, 242); "
            "border: 1px solid #2E2E32; border-radius: 22px; }"
            "QLabel { background: transparent; }"
            "QLabel#mini_dot { background: #E53935; border-radius: 5px; }"
            "QLabel#mini_timer { font-family: 'Cascadia Mono', 'Consolas', monospace; "
            "font-size: 15px; font-weight: 600; color: #FFFFFF; }"
            "QLabel#mini_count { color: #A0A0A8; font-size: 12px; }"
            "QPushButton { background: #242427; border: 1px solid #2E2E32; "
            "border-radius: 16px; min-width: 32px; max-width: 32px; "
            "min-height: 32px; max-height: 32px; padding: 0px; }"
            "QPushButton:hover { border-color: #6B6B72; }"
            "QPushButton#mini_stop_btn { background: #E53935; border-color: #E53935; }"
            "QPushButton#mini_stop_btn:hover { background: #FF4D4D; }"
        )
        lay = QHBoxLayout(pill)
        lay.setContentsMargins(14, 6, 8, 6)
        lay.setSpacing(10)

        dot = QLabel(pill)
        dot.setObjectName("mini_dot")
        dot.setFixedSize(10, 10)
        lay.addWidget(dot)

        self._timer_lbl = QLabel("00:00:00", pill)
        self._timer_lbl.setObjectName("mini_timer")
        lay.addWidget(self._timer_lbl)

        self._count_lbl = QLabel("0 个区域", pill)
        self._count_lbl.setObjectName("mini_count")
        lay.addWidget(self._count_lbl)

        self._btn_peek = QPushButton(pill)
        self._btn_peek.setObjectName("mini_peek_btn")
        self._btn_peek.setAccessibleName("闪亮区域边界")
        self._btn_peek.setToolTip("闪亮一下区域边界")
        self._btn_peek.setIcon(make_icon("frame", "#FFFFFF", 15))
        self._btn_peek.clicked.connect(self.peek_borders_requested.emit)
        lay.addWidget(self._btn_peek)

        self._btn_stop = QPushButton(pill)
        self._btn_stop.setObjectName("mini_stop_btn")
        self._btn_stop.setAccessibleName("停止录制")
        self._btn_stop.setToolTip("停止录制 (F9)")
        self._btn_stop.setIcon(make_icon("stop", "#FFFFFF", 14))
        self._btn_stop.clicked.connect(self.stop_requested.emit)
        lay.addWidget(self._btn_stop)

        outer.addWidget(pill)
        self.adjustSize()

    def set_region_count(self, count: int) -> None:
        self._count_lbl.setText(f"{count} 个区域")
        self.adjustSize()

    def set_elapsed(self, seconds: float) -> None:
        total = max(0, int(seconds))
        h = total // 3600
        m = (total % 3600) // 60
        s = total % 60
        self._timer_lbl.setText(f"{h:02d}:{m:02d}:{s:02d}")

    def showEvent(self, event) -> None:  # type: ignore[override]
        super().showEvent(event)
        self._excluder.exclude_window(self)

    def mousePressEvent(self, event) -> None:  # type: ignore[override]
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()

    def mouseMoveEvent(self, event) -> None:  # type: ignore[override]
        if self._drag_offset is not None and (event.buttons() & Qt.MouseButton.LeftButton):
            self.move(event.globalPosition().toPoint() - self._drag_offset)
            event.accept()

    def mouseReleaseEvent(self, _event) -> None:  # type: ignore[override]
        self._drag_offset = None
