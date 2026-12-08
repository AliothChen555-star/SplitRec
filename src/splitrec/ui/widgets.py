"""Reusable minimal UI controls (ToggleSwitch)."""

from __future__ import annotations

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QAbstractButton, QWidget


class ToggleSwitch(QAbstractButton):
    """Crisp pill-style toggle switch matching the black/grey/white recorder theme."""

    def __init__(self, checked: bool = False, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setCheckable(True)
        self.setChecked(checked)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(38, 22)
        self._hovered = False

    def sizeHint(self) -> QSize:
        return QSize(38, 22)

    def enterEvent(self, event) -> None:  # type: ignore[override]
        self._hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # type: ignore[override]
        self._hovered = False
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, _event) -> None:  # type: ignore[override]
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        checked = self.isChecked()
        enabled = self.isEnabled()
        rect = QRectF(1.0, 1.0, self.width() - 2.0, self.height() - 2.0)
        radius = rect.height() / 2.0

        if not enabled:
            track_bg = QColor("#1E1E21")
            track_border = QColor("#2A2A2E")
            thumb = QColor("#4A4A50")
        elif checked:
            track_bg = QColor("#FFFFFF")
            track_border = QColor("#FFFFFF")
            thumb = QColor("#0F0F10")
        else:
            track_bg = QColor("#242427")
            track_border = QColor("#5A5A62" if self._hovered else "#38383E")
            thumb = QColor("#A0A0A8" if self._hovered else "#7A7A84")

        p.setPen(QPen(track_border, 1.2))
        p.setBrush(track_bg)
        p.drawRoundedRect(rect, radius, radius)

        thumb_d = rect.height() - 6.0
        thumb_y = rect.top() + 3.0
        thumb_x = rect.right() - thumb_d - 3.0 if checked else rect.left() + 3.0
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(thumb)
        p.drawEllipse(QRectF(thumb_x, thumb_y, thumb_d, thumb_d))
        p.end()
