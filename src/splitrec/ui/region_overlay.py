"""Screenshot-style full-screen region selection overlay (M2).

Stores all regions in physical pixels relative to the target screen's top-left;
converts to logical coordinates only when painting and hit-testing.
"""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QFrame, QHBoxLayout, QPushButton, QWidget

from splitrec.core.models import MIN_REGION_SIZE, Region

HANDLE_HALF = 5  # logical px
MAX_REGIONS = 8
RATIOS: dict[str, tuple[int, int] | None] = {
    "free": None,
    "16:9": (16, 9),
    "9:16": (9, 16),
    "4:3": (4, 3),
    "1:1": (1, 1),
}


class RegionOverlay(QWidget):
    """Full-screen frozen-screenshot overlay for drawing and fine-tuning multiple regions."""

    confirmed = Signal(list)  # list[Region] in physical pixels
    cancelled = Signal()

    def __init__(
        self,
        screen: Any,
        existing: list[Region] | None = None,
        min_size: int = MIN_REGION_SIZE,
        monitor_id: str = "",
    ) -> None:
        super().__init__(
            None,
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool,
        )
        self.setObjectName("region_overlay")
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.CrossCursor)

        self._screen = screen
        self._dpr = float(screen.devicePixelRatio() or 1.0)
        self._min_size = min_size
        self._monitor_id = monitor_id
        self._shot: QPixmap = screen.grabWindow(0)
        self._shot_image: QImage = self._shot.toImage()
        self._bounds = QRect(0, 0, self._shot.width(), self._shot.height())

        # Bind to the target QScreen BEFORE setting geometry so Windows creates the window
        # directly at the target monitor's DPI without cross-DPI rescaling drift.
        self._apply_target_screen_geometry()

        self._regions: list[Region] = [
            Region(
                id=r.id,
                index=i + 1,
                name=r.name or f"区域{i + 1}",
                x=r.x,
                y=r.y,
                w=r.w,
                h=r.h,
                enabled=r.enabled,
                monitor_id=r.monitor_id or monitor_id,
            )
            for i, r in enumerate(existing or [])
        ]
        self._active: int = len(self._regions) - 1 if self._regions else -1
        self._drag: tuple[str, QPoint, QRect, bool] | None = None
        self._hover_phys: QPoint | None = None
        self._ratio_key: str = "free"

        self._toolbar = self._build_toolbar()
        self._position_toolbar()

    def _build_toolbar(self) -> QFrame:
        bar = QFrame(self)
        bar.setObjectName("overlay_toolbar")
        bar.setStyleSheet(
            "QFrame#overlay_toolbar { background: rgba(15,15,16,238); "
            "border: 1px solid #2E2E32; border-radius: 10px; }"
            "QPushButton { background: transparent; color: #A0A0A8; border: 1px solid transparent; "
            "border-radius: 6px; padding: 5px 10px; }"
            "QPushButton:hover { background: #242427; color: #FFFFFF; }"
            "QPushButton:checked { background: #242427; color: #FFFFFF; border-color: #2E2E32; }"
            "QPushButton#overlay_confirm { background: #FFFFFF; color: #0F0F10; font-weight: 600; }"
        )
        bar.setCursor(Qt.CursorShape.ArrowCursor)
        layout = QHBoxLayout(bar)
        layout.setContentsMargins(8, 6, 8, 6)
        layout.setSpacing(4)

        self._ratio_btns: dict[str, QPushButton] = {}
        labels = {"free": "自由", "16:9": "16:9", "9:16": "9:16", "4:3": "4:3", "1:1": "1:1"}
        for key, text in labels.items():
            btn = QPushButton(text, bar)
            btn.setObjectName(f"overlay_ratio_{key}")
            btn.setCheckable(True)
            btn.setChecked(key == "free")
            btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            btn.clicked.connect(lambda _=False, k=key: self._set_ratio(k))
            layout.addWidget(btn)
            self._ratio_btns[key] = btn

        btn_del = QPushButton("删除", bar)
        btn_del.setObjectName("overlay_delete")
        btn_del.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        btn_del.clicked.connect(self._delete_active)
        layout.addWidget(btn_del)

        btn_cancel = QPushButton("取消", bar)
        btn_cancel.setObjectName("overlay_cancel")
        btn_cancel.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        btn_cancel.clicked.connect(self._cancel)
        layout.addWidget(btn_cancel)

        btn_ok = QPushButton("完成", bar)
        btn_ok.setObjectName("overlay_confirm")
        btn_ok.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        btn_ok.clicked.connect(self.confirm)
        layout.addWidget(btn_ok)

        bar.adjustSize()
        return bar

    def _apply_target_screen_geometry(self) -> None:
        self.winId()
        wh = self.windowHandle()
        if wh is not None and hasattr(self._screen, "virtualGeometry"):
            wh.setScreen(self._screen)
        self.setGeometry(self._screen.geometry())

    def _position_toolbar(self) -> None:
        self._toolbar.adjustSize()
        x = max(12, (self.width() - self._toolbar.width()) // 2)
        y = max(12, self.height() - self._toolbar.height() - 24)
        self._toolbar.move(x, y)

    def resizeEvent(self, event) -> None:  # type: ignore[override]
        super().resizeEvent(event)
        self._position_toolbar()

    # ---- coordinate conversions (exact ratio between widget rect and physical screenshot) ----
    def _scale_xy(self) -> tuple[float, float]:
        sx = self._bounds.width() / max(1, self.width())
        sy = self._bounds.height() / max(1, self.height())
        return sx, sy

    def _to_phys(self, p: QPointF) -> QPoint:
        sx, sy = self._scale_xy()
        return QPoint(
            max(0, min(self._bounds.width(), round(p.x() * sx))),
            max(0, min(self._bounds.height(), round(p.y() * sy))),
        )

    def _to_logical(self, r: Region) -> QRectF:
        sx, sy = self._scale_xy()
        return QRectF(r.x / sx, r.y / sy, r.w / sx, r.h / sy)

    @staticmethod
    def _handles(lr: QRectF) -> dict[str, QPointF]:
        c = lr.center()
        return {
            "tl": lr.topLeft(),
            "t": QPointF(c.x(), lr.top()),
            "tr": lr.topRight(),
            "r": QPointF(lr.right(), c.y()),
            "br": lr.bottomRight(),
            "b": QPointF(c.x(), lr.bottom()),
            "bl": lr.bottomLeft(),
            "l": QPointF(lr.left(), c.y()),
        }

    def _hit_test(self, pos: QPointF) -> tuple[int, str | None]:
        tol = HANDLE_HALF + 3
        if 0 <= self._active < len(self._regions):
            lr = self._to_logical(self._regions[self._active])
            for name, pt in self._handles(lr).items():
                if abs(pos.x() - pt.x()) <= tol and abs(pos.y() - pt.y()) <= tol:
                    return self._active, name
        for i in reversed(range(len(self._regions))):
            lr = self._to_logical(self._regions[i])
            if lr.contains(pos):
                return i, "move"
        return -1, None

    def _apply_drag(
        self,
        mode: str,
        start: QRect,
        delta: QPoint,
        lock_aspect: bool,
        from_center: bool,
    ) -> QRect:
        bw, bh = self._bounds.width(), self._bounds.height()
        if mode == "move":
            nx = max(0, min(start.x() + delta.x(), bw - start.width()))
            ny = max(0, min(start.y() + delta.y(), bh - start.height()))
            return QRect(nx, ny, start.width(), start.height())

        x1, y1 = start.x(), start.y()
        x2, y2 = start.x() + start.width(), start.y() + start.height()
        if "l" in mode:
            x1 += delta.x()
            if from_center:
                x2 -= delta.x()
        if "r" in mode:
            x2 += delta.x()
            if from_center:
                x1 -= delta.x()
        if "t" in mode:
            y1 += delta.y()
            if from_center:
                y2 -= delta.y()
        if "b" in mode:
            y2 += delta.y()
            if from_center:
                y1 -= delta.y()

        nx1, nx2 = max(0, min(x1, x2)), min(bw, max(x1, x2))
        ny1, ny2 = max(0, min(y1, y2)), min(bh, max(y1, y2))
        w, h = nx2 - nx1, ny2 - ny1

        ratio = RATIOS.get(self._ratio_key)
        if ratio is None and lock_aspect and start.width() > 0 and start.height() > 0:
            ratio = (start.width(), start.height())
        if ratio is not None and w > 0:
            rw, rh = ratio
            h = round(w * rh / rw)
            if ny1 + h > bh:
                h = bh - ny1
                w = round(h * rw / rh)
        return QRect(nx1, ny1, max(0, w), max(0, h))

    def _set_ratio(self, key: str) -> None:
        self._ratio_key = key
        for k, btn in self._ratio_btns.items():
            btn.setChecked(k == key)
        ratio = RATIOS.get(key)
        if ratio is not None and 0 <= self._active < len(self._regions):
            r = self._regions[self._active]
            rw, rh = ratio
            nh = round(r.w * rh / rw)
            nw = r.w
            if nh > self._bounds.height():
                nh = self._bounds.height()
                nw = round(nh * rw / rh)
            self._regions[self._active] = Region(
                id=r.id, index=r.index, name=r.name, x=r.x, y=r.y, w=nw, h=nh
            ).normalized(self._bounds.width(), self._bounds.height(), min_size=self._min_size)
            self.update()

    def _delete_active(self) -> None:
        if 0 <= self._active < len(self._regions):
            del self._regions[self._active]
            self._reindex()
            self._active = len(self._regions) - 1
            self.update()

    def _reindex(self) -> None:
        for i, r in enumerate(self._regions):
            r.index = i + 1
            if not r.name or r.name.startswith("区域"):
                r.name = f"区域{i + 1}"

    def _cancel(self) -> None:
        self.cancelled.emit()
        self.close()

    def confirm(self) -> None:
        bw, bh = self._bounds.width(), self._bounds.height()
        cleaned = [
            r.normalized(bw, bh, min_size=self._min_size)
            for r in self._regions
            if r.w >= self._min_size and r.h >= self._min_size
        ]
        for i, r in enumerate(cleaned):
            r.index = i + 1
            r.monitor_id = r.monitor_id or self._monitor_id
            if not r.name:
                r.name = f"区域{i + 1}"
        self.confirmed.emit(cleaned)
        self.close()

    # ---- mouse & keyboard events ----
    def mousePressEvent(self, e) -> None:  # type: ignore[override]
        pos = e.position()
        idx, mode = self._hit_test(pos)
        if e.button() == Qt.MouseButton.RightButton:
            if idx >= 0:
                del self._regions[idx]
                self._reindex()
                self._active = len(self._regions) - 1
                self.update()
            else:
                self._cancel()
            return
        if e.button() != Qt.MouseButton.LeftButton:
            return
        phys = self._to_phys(pos)
        if mode is None:
            if len(self._regions) >= MAX_REGIONS:
                return
            new_idx = len(self._regions) + 1
            self._regions.append(
                Region(
                    x=phys.x(),
                    y=phys.y(),
                    w=0,
                    h=0,
                    name=f"区域{new_idx}",
                    index=new_idx,
                    monitor_id=self._monitor_id,
                )
            )
            self._active = len(self._regions) - 1
            self._drag = ("br", phys, QRect(phys.x(), phys.y(), 0, 0), True)
        else:
            self._active = idx
            r = self._regions[idx]
            self._drag = (mode, phys, QRect(r.x, r.y, r.w, r.h), False)
        self.update()

    def mouseMoveEvent(self, e) -> None:  # type: ignore[override]
        pos = e.position()
        self._hover_phys = self._to_phys(pos)
        if self._drag is None:
            _, mode = self._hit_test(pos)
            cursor_map = {
                "move": Qt.CursorShape.SizeAllCursor,
                "tl": Qt.CursorShape.SizeFDiagCursor,
                "br": Qt.CursorShape.SizeFDiagCursor,
                "tr": Qt.CursorShape.SizeBDiagCursor,
                "bl": Qt.CursorShape.SizeBDiagCursor,
                "t": Qt.CursorShape.SizeVerCursor,
                "b": Qt.CursorShape.SizeVerCursor,
                "l": Qt.CursorShape.SizeHorCursor,
                "r": Qt.CursorShape.SizeHorCursor,
            }
            self.setCursor(cursor_map.get(mode or "", Qt.CursorShape.CrossCursor))
            self.update()
            return

        mode, press, start, _fresh = self._drag
        mods = e.modifiers()
        rect = self._apply_drag(
            mode,
            start,
            self._hover_phys - press,
            lock_aspect=bool(mods & Qt.KeyboardModifier.ShiftModifier),
            from_center=bool(mods & Qt.KeyboardModifier.AltModifier),
        )
        r = self._regions[self._active]
        r.x, r.y, r.w, r.h = rect.x(), rect.y(), rect.width(), rect.height()
        self.update()

    def mouseReleaseEvent(self, _e) -> None:  # type: ignore[override]
        if self._drag is not None and 0 <= self._active < len(self._regions):
            _mode, _press, _start, fresh = self._drag
            r = self._regions[self._active]
            if fresh and (r.w < 16 or r.h < 16):
                del self._regions[self._active]
                self._reindex()
                self._active = len(self._regions) - 1
            else:
                self._regions[self._active] = r.normalized(
                    self._bounds.width(), self._bounds.height(), min_size=self._min_size
                )
        self._drag = None
        self.update()

    def mouseDoubleClickEvent(self, _e) -> None:  # type: ignore[override]
        self.confirm()

    def keyPressEvent(self, e) -> None:  # type: ignore[override]
        key, mods = e.key(), e.modifiers()
        if key == Qt.Key.Key_Escape:
            self._cancel()
            return
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.confirm()
            return
        if not (0 <= self._active < len(self._regions)):
            return
        if key in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            self._delete_active()
            return

        step = 10 if (mods & Qt.KeyboardModifier.ShiftModifier) else 1
        delta_map = {
            Qt.Key.Key_Left: QPoint(-step, 0),
            Qt.Key.Key_Right: QPoint(step, 0),
            Qt.Key.Key_Up: QPoint(0, -step),
            Qt.Key.Key_Down: QPoint(0, step),
        }
        delta = delta_map.get(key)
        if delta is not None:
            r = self._regions[self._active]
            mode = "br" if (mods & Qt.KeyboardModifier.ControlModifier) else "move"
            if mode == "br":
                # Keep even increments when resizing via keyboard
                dx = delta.x() * 2 if abs(delta.x()) == 1 else delta.x()
                dy = delta.y() * 2 if abs(delta.y()) == 1 else delta.y()
                delta = QPoint(dx, dy)
            rect = self._apply_drag(mode, QRect(r.x, r.y, r.w, r.h), delta, False, False)
            self._regions[self._active] = Region(
                id=r.id,
                index=r.index,
                name=r.name,
                x=rect.x(),
                y=rect.y(),
                w=rect.width(),
                h=rect.height(),
            ).normalized(self._bounds.width(), self._bounds.height(), min_size=self._min_size)
            self.update()

    def showEvent(self, e) -> None:  # type: ignore[override]
        super().showEvent(e)
        self._apply_target_screen_geometry()
        self._position_toolbar()
        self.activateWindow()
        self.raise_()

    # ---- painting ----
    def paintEvent(self, _e) -> None:  # type: ignore[override]
        p = QPainter(self)
        p.drawPixmap(QRectF(self.rect()), self._shot, QRectF(self._shot.rect()))

        mask = QPainterPath()
        mask.addRect(QRectF(self.rect()))
        holes = QPainterPath()
        for r in self._regions:
            if r.w > 0 and r.h > 0:
                holes.addRect(self._to_logical(r))
        p.fillPath(mask.subtracted(holes), QColor(0, 0, 0, 128))

        # Top-left quick hint
        p.fillRect(QRectF(14, 12, 430, 28), QColor(0, 0, 0, 180))
        p.setPen(QColor("#A0A0A8"))
        p.drawText(
            QPointF(24, 30),
            "拖拽新建多区域 · 方向键微调 · Delete 删除 · Enter 完成 · Esc 取消",
        )

        mono = QFont("Cascadia Mono", 10)
        p.setFont(mono)
        for i, r in enumerate(self._regions):
            if r.w <= 0 or r.h <= 0:
                continue
            lr = self._to_logical(r)
            selected = i == self._active
            pen = QPen(
                QColor(255, 255, 255, 255 if selected else 175),
                2 if selected else 1,
                Qt.PenStyle.SolidLine if selected else Qt.PenStyle.DashLine,
            )
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRect(lr)

            tag = f"{i + 1}  {r.w}×{r.h}  ({r.x}, {r.y})"
            tw = 14 + 8 * len(tag)
            ty = lr.top() - 24 if lr.top() > 28 else lr.top() + 4
            p.fillRect(QRectF(lr.left(), ty, tw, 20), QColor(0, 0, 0, 205))
            p.setPen(Qt.GlobalColor.white)
            p.drawText(QPointF(lr.left() + 6, ty + 14), tag)

            if selected:
                p.setBrush(Qt.GlobalColor.white)
                p.setPen(QPen(QColor("#0F0F10"), 1))
                for pt in self._handles(lr).values():
                    p.drawRect(
                        QRectF(
                            pt.x() - HANDLE_HALF,
                            pt.y() - HANDLE_HALF,
                            HANDLE_HALF * 2,
                            HANDLE_HALF * 2,
                        )
                    )

        self._paint_magnifier(p)
        p.end()

    def _paint_magnifier(self, p: QPainter) -> None:
        if self._hover_phys is None or self._shot_image.isNull():
            return
        px, py = self._hover_phys.x(), self._hover_phys.y()
        sx, sy = self._scale_xy()
        lx, ly = px / sx, py / sy
        box = 120
        ox = lx + 20 if lx + 20 + box < self.width() else lx - 20 - box
        oy = ly + 20 if ly + 20 + box + 24 < self.height() else ly - 44 - box

        half = 7  # 15x15 physical pixel patch
        patch = QRect(px - half, py - half, half * 2 + 1, half * 2 + 1).intersected(self._bounds)
        if patch.isEmpty():
            return
        cropped = self._shot_image.copy(patch)
        zoomed = QPixmap.fromImage(cropped).scaled(
            box,
            box,
            Qt.AspectRatioMode.IgnoreAspectRatio,
            Qt.TransformationMode.FastTransformation,
        )
        p.drawPixmap(int(ox), int(oy), zoomed)
        p.setPen(QPen(QColor("#FFFFFF"), 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRect(QRectF(ox, oy, box, box))

        # Center crosshair
        cx, cy = ox + box / 2, oy + box / 2
        p.setPen(QPen(QColor("#E53935"), 1))
        p.drawLine(QPointF(cx, oy), QPointF(cx, oy + box))
        p.drawLine(QPointF(ox, cy), QPointF(ox + box, cy))

        # Coordinate strip
        p.fillRect(QRectF(ox, oy + box, box, 22), QColor(15, 15, 16, 230))
        p.setPen(Qt.GlobalColor.white)
        p.drawText(QPointF(ox + 6, oy + box + 15), f"{px}, {py}")
