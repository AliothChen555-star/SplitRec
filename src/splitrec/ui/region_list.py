"""Interactive multi-monitor region list with physical-pixel numeric spinboxes."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from splitrec.core.models import MonitorInfo, Region
from splitrec.ui.theme import make_icon


class _StepSpinBox(QSpinBox):
    """SpinBox supporting Shift+Wheel for ±10 px nudging."""

    def wheelEvent(self, event) -> None:  # type: ignore[override]
        if not self.hasFocus():
            event.ignore()
            return
        delta = 1 if event.angleDelta().y() > 0 else -1
        step = 10 if (event.modifiers() & Qt.KeyboardModifier.ShiftModifier) else self.singleStep()
        self.setValue(self.value() + delta * step)
        event.accept()


class _RegionRow(QFrame):
    selected = Signal(str)
    changed = Signal(object)  # Region
    deleted = Signal(str)

    def __init__(
        self,
        region: Region,
        screen_w: int,
        screen_h: int,
        is_selected: bool,
        monitor_badge: str = "",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._region = region
        self._screen_w = screen_w
        self._screen_h = screen_h
        self._syncing = False

        obj_name = f"region_row_{region.index}"
        self.setObjectName(obj_name)
        selected_css = (
            f"QFrame#{obj_name} {{ background: #1A1A1C; border: 1px solid #2E2E32; "
            "border-radius: 6px; }"
        )
        idle_css = (
            f"QFrame#{obj_name} {{ background: transparent; border: 1px solid transparent; "
            "border-radius: 6px; }"
        )
        self.setStyleSheet(selected_css if is_selected else idle_css)
        self.setFixedHeight(36)

        lay = QHBoxLayout(self)
        lay.setContentsMargins(6, 3, 4, 3)
        lay.setSpacing(4)

        badge = QLabel(str(region.index), self)
        badge.setProperty("role", "badge")
        badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(badge)

        if monitor_badge:
            mb = QLabel(monitor_badge, self)
            mb.setObjectName(f"region_mon_{region.index}")
            mb.setStyleSheet(
                "background: #242427; color: #A0A0A8; border: 1px solid #2E2E32; "
                "border-radius: 4px; font-size: 11px; padding: 0px 4px;"
            )
            mb.setFixedHeight(18)
            lay.addWidget(mb)

        self._name = QLineEdit(region.name or f"区域{region.index}", self)
        self._name.setObjectName(f"region_name_{region.index}")
        self._name.setFixedWidth(56 if monitor_badge else 68)
        self._name.textEdited.connect(self._emit_change)
        lay.addWidget(self._name)

        self._spins: dict[str, _StepSpinBox] = {}
        for key, max_val, step in [
            ("x", screen_w, 1),
            ("y", screen_h, 1),
            ("w", screen_w, 2),
            ("h", screen_h, 2),
        ]:
            lbl = QLabel(key.upper(), self)
            lbl.setProperty("role", "muted")
            lay.addWidget(lbl)
            sp = _StepSpinBox(self)
            sp.setObjectName(f"region_{region.index}_{key}")
            sp.setRange(0, max(2, max_val))
            sp.setSingleStep(step)
            sp.setFixedWidth(48)
            sp.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
            sp.setValue(getattr(region, key))
            sp.valueChanged.connect(self._emit_change)
            lay.addWidget(sp)
            self._spins[key] = sp

        lay.addStretch()

        rm = QPushButton(self)
        rm.setObjectName(f"region_delete_{region.index}")
        rm.setAccessibleName(f"删除区域 {region.index}")
        rm.setProperty("variant", "ghost")
        rm.setIcon(make_icon("x", "#6B6B72", 14))
        rm.setFixedSize(24, 24)
        rm.clicked.connect(lambda: self.deleted.emit(self._region.id))
        lay.addWidget(rm)

    def mousePressEvent(self, event) -> None:  # type: ignore[override]
        self.selected.emit(self._region.id)
        super().mousePressEvent(event)

    def _emit_change(self) -> None:
        if self._syncing:
            return
        updated = Region(
            id=self._region.id,
            index=self._region.index,
            name=self._name.text().strip() or f"区域{self._region.index}",
            x=self._spins["x"].value(),
            y=self._spins["y"].value(),
            w=self._spins["w"].value(),
            h=self._spins["h"].value(),
            enabled=self._region.enabled,
            monitor_id=self._region.monitor_id,
        ).normalized(self._screen_w, self._screen_h)
        self._region = updated
        self.changed.emit(updated)


class RegionListWidget(QScrollArea):
    """Fixed-height scrollable list of regions across all monitors."""

    region_selected = Signal(str)
    region_changed = Signal(object)  # Region
    region_deleted = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("region_list")
        self.setWidgetResizable(True)
        self.setFixedHeight(118)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        self._container = QWidget(self)
        self._layout = QVBoxLayout(self._container)
        self._layout.setContentsMargins(0, 0, 2, 0)
        self._layout.setSpacing(4)
        self._empty_lbl = QLabel(
            "点击「框选区域」或「分屏模板」添加录制区块（支持跨多显示器）",
            self._container,
        )
        self._empty_lbl.setProperty("role", "muted")
        self._empty_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._layout.addWidget(self._empty_lbl)
        self._layout.addStretch()
        self.setWidget(self._container)

    def set_regions(
        self,
        regions: list[Region],
        selected_id: str | None,
        monitors: dict[str, MonitorInfo],
        fallback_w: int = 1920,
        fallback_h: int = 1080,
    ) -> None:
        # Remove old rows immediately so deleted widgets never ghost over new rows
        while self._layout.count() > 2:
            item = self._layout.takeAt(1)
            w = item.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()

        self._empty_lbl.setVisible(len(regions) == 0)
        show_mon_badge = len(monitors) > 1
        mon_order = {mid: idx + 1 for idx, mid in enumerate(monitors)}

        for r in regions:
            mon = monitors.get(r.monitor_id)
            sw = mon.width if mon is not None else fallback_w
            sh = mon.height if mon is not None else fallback_h
            badge = (
                f"屏{mon_order[r.monitor_id]}"
                if (show_mon_badge and r.monitor_id in mon_order)
                else ""
            )
            row = _RegionRow(r, sw, sh, r.id == selected_id, badge, self._container)
            row.selected.connect(self.region_selected.emit)
            row.changed.connect(self.region_changed.emit)
            row.deleted.connect(self.region_deleted.emit)
            self._layout.insertWidget(self._layout.count() - 1, row)
