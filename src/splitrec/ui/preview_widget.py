"""Live monitor thumbnail with interactive region boxes and empty-state prompt."""

from __future__ import annotations

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QLabel, QPushButton, QVBoxLayout, QWidget

from splitrec.core.models import Region


class PreviewWidget(QWidget):
    """Displays a scaled preview of the selected monitor with live-linked region boxes."""

    region_selected = Signal(str)  # region.id
    pick_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("preview_widget")
        self.setFixedHeight(184)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        self._screen_w: int = 1920
        self._screen_h: int = 1080
        self._pixmap: QPixmap | None = None
        self._regions: list[Region] = []
        self._selected_id: str | None = None

        self._empty_box = QWidget(self)
        self._empty_box.setObjectName("preview_empty_overlay")
        self._empty_box.setStyleSheet(
            "QWidget#preview_empty_overlay { "
            "background: rgba(15, 15, 16, 185); border-radius: 6px; }"
        )
        lay = QVBoxLayout(self._empty_box)
        lay.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.setSpacing(10)
        self._empty_lbl = QLabel("还没有录制区域", self._empty_box)
        self._empty_lbl.setProperty("role", "secondary")
        self._empty_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._empty_btn = QPushButton("框选第一个区域", self._empty_box)
        self._empty_btn.setObjectName("empty_pick_btn")
        self._empty_btn.setProperty("variant", "primary")
        self._empty_btn.clicked.connect(self.pick_requested.emit)
        lay.addWidget(self._empty_lbl)
        lay.addWidget(self._empty_btn, alignment=Qt.AlignmentFlag.AlignCenter)

    def set_monitor_size(self, width: int, height: int) -> None:
        self._screen_w = max(2, width)
        self._screen_h = max(2, height)
        self.update()

    def set_snapshot(self, pixmap: QPixmap | None) -> None:
        self._pixmap = pixmap
        self.update()

    def set_regions(
        self,
        regions: list[Region],
        selected_id: str | None,
        total_region_count: int | None = None,
    ) -> None:
        self._regions = list(regions)
        self._selected_id = selected_id
        total = len(self._regions) if total_region_count is None else total_region_count
        if len(self._regions) == 0:
            if total > 0:
                self._empty_lbl.setText(f"当前显示器暂无区域（其他屏已有 {total} 个区域）")
                self._empty_btn.setText("在此屏添加区域")
            else:
                self._empty_lbl.setText("还没有录制区域")
                self._empty_btn.setText("框选第一个区域")
            self._empty_box.setVisible(True)
        else:
            self._empty_box.setVisible(False)
        self.update()

    def _draw_rect(self) -> QRectF:
        w, h = float(self.width()), float(self.height())
        aspect = self._screen_w / max(1, self._screen_h)
        if w / max(1.0, h) > aspect:
            dh = h
            dw = dh * aspect
        else:
            dw = w
            dh = dw / aspect
        return QRectF((w - dw) / 2.0, (h - dh) / 2.0, dw, dh)

    def _region_rect(self, r: Region, canvas: QRectF) -> QRectF:
        sx = canvas.width() / self._screen_w
        sy = canvas.height() / self._screen_h
        return QRectF(
            canvas.left() + r.x * sx,
            canvas.top() + r.y * sy,
            r.w * sx,
            r.h * sy,
        )

    def resizeEvent(self, event) -> None:  # type: ignore[override]
        super().resizeEvent(event)
        self._empty_box.setGeometry(self.rect())

    def mousePressEvent(self, event) -> None:  # type: ignore[override]
        if event.button() != Qt.MouseButton.LeftButton or not self._regions:
            return
        canvas = self._draw_rect()
        pos = event.position()
        for r in reversed(self._regions):
            if self._region_rect(r, canvas).contains(pos):
                self.region_selected.emit(r.id)
                return

    def paintEvent(self, _event) -> None:  # type: ignore[override]
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        canvas = self._draw_rect()

        # Background frame: explicitly set target DPR so a high-DPI monitor snapshot
        # (e.g. 150%/200% grabWindow) NEVER shrinks into the top-left corner on a 100% window.
        p.fillRect(canvas, QColor("#1A1A1C"))
        if self._pixmap is not None and not self._pixmap.isNull():
            widget_dpr = float(self.devicePixelRatioF() or 1.0)
            target_w = max(1, round(canvas.width() * widget_dpr))
            target_h = max(1, round(canvas.height() * widget_dpr))
            scaled = self._pixmap.scaled(
                target_w,
                target_h,
                Qt.AspectRatioMode.IgnoreAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            scaled.setDevicePixelRatio(widget_dpr)
            p.drawPixmap(canvas.toRect(), scaled)

        p.setPen(QPen(QColor("#2E2E32"), 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRect(canvas)

        mono = QFont("Cascadia Mono", 9)
        mono.setBold(True)
        p.setFont(mono)
        for r in self._regions:
            rr = self._region_rect(r, canvas)
            selected = r.id == self._selected_id
            alpha = 255 if r.enabled else 90
            if selected:
                p.setPen(QPen(QColor(255, 255, 255, alpha), 2, Qt.PenStyle.SolidLine))
                p.setBrush(QColor(255, 255, 255, 18))
            else:
                p.setPen(QPen(QColor(255, 255, 255, int(alpha * 0.65)), 1, Qt.PenStyle.DashLine))
                p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRect(rr)

            badge = QRectF(rr.left(), rr.top(), 18, 18)
            p.fillRect(badge, QColor(255, 255, 255, alpha))
            p.setPen(QColor("#0F0F10"))
            p.drawText(badge, Qt.AlignmentFlag.AlignCenter, str(r.index))

        # Subtle bottom-right resolution caption (right-aligned inside canvas)
        p.setPen(QColor("#A0A0A8"))
        p.setFont(QFont("Cascadia Mono", 8))
        p.drawText(
            canvas.adjusted(0, 0, -6, -4),
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignBottom,
            f"{self._screen_w}×{self._screen_h}",
        )
        p.end()
