"""Click-through red border flash overlay (briefly lights up ~1.5s when recording starts)."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QWidget

from splitrec.core.models import Region
from splitrec.platform.win.capture_exclude import WinCaptureExcluder


class BorderFlashOverlay(QWidget):
    """Shows red borders around recording regions briefly (~1.5s fade-out), then hides itself.

    Click-through (`WindowTransparentForInput`) and excluded from Windows capture via
    `WDA_EXCLUDEFROMCAPTURE` so it never interferes with work or appears in recordings.
    """

    def __init__(
        self,
        excluder: WinCaptureExcluder | None = None,
        duration_ms: int = 1500,
    ) -> None:
        super().__init__(
            None,
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowTransparentForInput,
        )
        self.setObjectName("border_flash_overlay")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)

        self._excluder = excluder or WinCaptureExcluder()
        self._duration_ms = max(200, duration_ms)
        self._dpr: float = 1.0
        self._regions: list[Region] = []
        self._elapsed_ms: int = 0
        self._alpha: float = 0.0

        self._timer = QTimer(self)
        self._timer.setInterval(30)
        self._timer.timeout.connect(self._tick)

    def flash(self, screen: Any, regions: list[Region]) -> None:
        """Display red borders on `screen` for ~1.5s and fade out automatically."""
        self._dpr = float(screen.devicePixelRatio() or 1.0)
        self._regions = [r for r in regions if r.enabled]
        if not self._regions:
            return
        self.setGeometry(screen.geometry())
        self._elapsed_ms = 0
        self._alpha = 1.0
        self.show()
        self._excluder.exclude_window(self)
        self.update()
        self._timer.start()

    def _tick(self) -> None:
        self._elapsed_ms += self._timer.interval()
        t = self._elapsed_ms / self._duration_ms
        if t >= 1.0:
            self._timer.stop()
            self._alpha = 0.0
            self.hide()
            return
        if t < 0.12:
            self._alpha = t / 0.12
        elif t < 0.58:
            self._alpha = 1.0
        else:
            self._alpha = max(0.0, 1.0 - (t - 0.58) / 0.42)
        self.update()

    def paintEvent(self, _event) -> None:  # type: ignore[override]
        if self._alpha <= 0.01 or not self._regions:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        alpha_u8 = max(0, min(255, int(self._alpha * 255)))
        fill_u8 = max(0, min(255, int(self._alpha * 28)))

        pen = QPen(QColor(229, 57, 53, alpha_u8), 2, Qt.PenStyle.SolidLine)
        font = QFont("Cascadia Mono", 9)
        font.setBold(True)
        p.setFont(font)

        d = self._dpr
        for i, r in enumerate(self._regions):
            lr = QRectF(r.x / d, r.y / d, r.w / d, r.h / d)
            p.setPen(pen)
            p.setBrush(QColor(229, 57, 53, fill_u8))
            p.drawRect(lr)

            badge = QRectF(lr.left(), lr.top(), 20, 18)
            p.fillRect(badge, QColor(229, 57, 53, alpha_u8))
            p.setPen(QColor(255, 255, 255, alpha_u8))
            p.drawText(badge, Qt.AlignmentFlag.AlignCenter, str(i + 1))
        p.end()
