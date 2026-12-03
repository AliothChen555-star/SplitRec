"""Interactive region list with physical-pixel numeric spinboxes."""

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

from splitrec.core.models import Region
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
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._region = region
        self._screen_w = screen_w
        self._screen_h = screen_h
        self._syncing = False

        self.setObjectName(f"region_row_{region.index}")
        selected_css = (
            "QFrame { background: #1A1A1C; border: 1px solid #2E2E32; border-radius: 6px; }"
        )
        idle_css = (
            "QFrame { background: transparent; border: 1px solid transparent; border-radius: 6px; }"
        )
        self.setStyleSheet(selected_css if is_selected else idle_css)

        lay = QHBoxLayout(self)
        lay.setContentsMargins(6, 4, 4, 4)
        lay.setSpacing(5)

        badge = QLabel(str(region.index), self)
        badge.setProperty("role", "badge")
        badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(badge)

        self._name = QLineEdit(region.name or f"区域{region.index}", self)
        self._name.setObjectName(f"region_name_{region.index}")
        self._name.setFixedWidth(66)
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
            sp.setFixedWidth(56)
            sp.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
            sp.setValue(getattr(region, key))
            sp.valueChanged.connect(self._emit_change)
            lay.addWidget(sp)
            self._spins[key] = sp

        rm = QPushButton(self)
        rm.setObjectName(f"region_delete_{region.index}")
        rm.setAccessibleName(f"删除区域 {region.index}")
        rm.setProperty("variant", "ghost")
        rm.setIcon(make_icon("x", "#6B6B72", 14))
        rm.setFixedSize(26, 26)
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
        ).normalized(self._screen_w, self._screen_h)
        self._region = updated
        self.changed.emit(updated)


class RegionListWidget(QScrollArea):
    """Scrollable list of regions synchronized with PreviewWidget."""

    region_selected = Signal(str)
    region_changed = Signal(object)  # Region
    region_deleted = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("region_list")
        self.setWidgetResizable(True)
        self.setMaximumHeight(160)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        self._container = QWidget(self)
        self._layout = QVBoxLayout(self._container)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(4)
        self._layout.addStretch()
        self.setWidget(self._container)

    def set_regions(
        self,
        regions: list[Region],
        selected_id: str | None,
        screen_w: int,
        screen_h: int,
    ) -> None:
        while self._layout.count() > 1:
            item = self._layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()

        for r in regions:
            row = _RegionRow(r, screen_w, screen_h, r.id == selected_id, self._container)
            row.selected.connect(self.region_selected.emit)
            row.changed.connect(self.region_changed.emit)
            row.deleted.connect(self.region_deleted.emit)
            self._layout.insertWidget(self._layout.count() - 1, row)
