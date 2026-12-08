"""Minimal dual-channel audio mixer panel (System Sound + Microphone)."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from splitrec.core.models import RecordingProfile
from splitrec.ui.theme import make_icon
from splitrec.ui.widgets import AudioLevelMeter, ToggleSwitch


class _ChannelCard(QFrame):
    """One compact audio source row: Toggle + Icon + Label + LevelMeter / Device + Volume."""

    changed = Signal()

    def __init__(
        self,
        prefix: str,
        title: str,
        icon_name: str,
        default_device_label: str,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName(f"audio_card_{prefix}")
        self.setStyleSheet(
            f"QFrame#audio_card_{prefix} {{ background: #1A1A1C; border: 1px solid #2E2E32; "
            "border-radius: 8px; }"
        )
        self._default_label = default_device_label
        self._syncing = False

        root = QVBoxLayout(self)
        root.setContentsMargins(10, 8, 10, 8)
        root.setSpacing(7)

        # Line 1: toggle + icon + title + live level meter
        top = QHBoxLayout()
        top.setSpacing(8)
        self.toggle = ToggleSwitch(False, self)
        self.toggle.setObjectName(f"{prefix}_toggle")
        self.toggle.setAccessibleName(f"录制{title}")
        self.toggle.toggled.connect(self._on_toggled)
        top.addWidget(self.toggle)

        ico = QLabel(self)
        ico.setPixmap(make_icon(icon_name, "#FFFFFF", 15).pixmap(15, 15))
        ico.setFixedSize(16, 16)
        top.addWidget(ico)

        lbl = QLabel(title, self)
        top.addWidget(lbl)
        top.addStretch()

        self.meter = AudioLevelMeter(bars=10, parent=self)
        self.meter.setObjectName(f"{prefix}_level_meter")
        top.addWidget(self.meter)
        root.addLayout(top)

        # Line 2: device selector + volume slider + percentage
        bot = QHBoxLayout()
        bot.setSpacing(8)
        self.device_combo = QComboBox(self)
        self.device_combo.setObjectName(f"{prefix}_device_combo")
        self.device_combo.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.device_combo.setMinimumContentsLength(10)
        self.device_combo.addItem(default_device_label, "default")
        self.device_combo.currentIndexChanged.connect(self._emit_if_not_syncing)
        bot.addWidget(self.device_combo, 1)

        self.volume_slider = QSlider(Qt.Orientation.Horizontal, self)
        self.volume_slider.setObjectName(f"{prefix}_volume_slider")
        self.volume_slider.setRange(0, 200)
        self.volume_slider.setValue(100)
        self.volume_slider.setFixedWidth(96)
        self.volume_slider.setToolTip("音量增益 (0%–200%)")
        self.volume_slider.valueChanged.connect(self._on_volume_changed)
        bot.addWidget(self.volume_slider)

        self.volume_lbl = QLabel("100%", self)
        self.volume_lbl.setObjectName(f"{prefix}_volume_label")
        self.volume_lbl.setProperty("role", "mono")
        self.volume_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.volume_lbl.setFixedWidth(36)
        bot.addWidget(self.volume_lbl)
        root.addLayout(bot)

    def set_devices(self, devices: list[tuple[str, str]], selected: str) -> None:
        self._syncing = True
        self.device_combo.clear()
        self.device_combo.addItem(self._default_label, "default")
        for _idx, name in devices:
            self.device_combo.addItem(name, name)
        idx = self.device_combo.findData(selected)
        self.device_combo.setCurrentIndex(max(0, idx))
        self._syncing = False

    def set_state(self, enabled: bool, device: str, volume: int) -> None:
        self._syncing = True
        self.toggle.setChecked(enabled)
        idx = self.device_combo.findData(device)
        if idx >= 0:
            self.device_combo.setCurrentIndex(idx)
        vol = max(0, min(200, int(volume)))
        self.volume_slider.setValue(vol)
        self.volume_lbl.setText(f"{vol}%")
        self._apply_enabled_visuals(enabled)
        self._syncing = False

    def _apply_enabled_visuals(self, enabled: bool) -> None:
        self.device_combo.setEnabled(enabled)
        self.volume_slider.setEnabled(enabled)
        self.meter.set_active(enabled)

    def _on_toggled(self, checked: bool) -> None:
        self._apply_enabled_visuals(checked)
        self._emit_if_not_syncing()

    def _on_volume_changed(self, value: int) -> None:
        self.volume_lbl.setText(f"{value}%")
        self._emit_if_not_syncing()

    def _emit_if_not_syncing(self) -> None:
        if not self._syncing:
            self.changed.emit()


class AudioPanel(QWidget):
    """Unified audio controls: System Sound + Microphone with device picker, volume & live meter."""

    audio_changed = Signal()
    refresh_devices_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("audio_panel")

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(6)

        head = QHBoxLayout()
        head.setSpacing(6)
        lbl = QLabel("音频源与音量", self)
        lbl.setProperty("role", "secondary")
        head.addWidget(lbl)
        head.addStretch()

        self._btn_refresh = QPushButton("刷新设备", self)
        self._btn_refresh.setObjectName("audio_refresh_btn")
        self._btn_refresh.setProperty("variant", "ghost")
        self._btn_refresh.setIcon(make_icon("refresh", "#A0A0A8", 13))
        self._btn_refresh.clicked.connect(self.refresh_devices_requested.emit)
        head.addWidget(self._btn_refresh)
        root.addLayout(head)

        self.system_card = _ChannelCard(
            prefix="system_sound",
            title="系统声音",
            icon_name="volume",
            default_device_label="跟随默认播放设备",
            parent=self,
        )
        self.system_card.changed.connect(self.audio_changed.emit)
        root.addWidget(self.system_card)

        self.mic_card = _ChannelCard(
            prefix="mic_audio",
            title="麦克风",
            icon_name="mic",
            default_device_label="跟随默认麦克风",
            parent=self,
        )
        self.mic_card.changed.connect(self.audio_changed.emit)
        root.addWidget(self.mic_card)

    def set_devices(
        self,
        system_devices: list[tuple[str, str]],
        mic_devices: list[tuple[str, str]],
        profile: RecordingProfile,
    ) -> None:
        self.system_card.set_devices(system_devices, profile.audio_device)
        self.mic_card.set_devices(mic_devices, profile.mic_device)

    def load_from_profile(self, profile: RecordingProfile) -> None:
        self.system_card.set_state(
            profile.record_system_audio,
            profile.audio_device,
            profile.system_audio_volume,
        )
        self.mic_card.set_state(
            profile.record_mic_audio,
            profile.mic_device,
            profile.mic_volume,
        )

    def write_to_profile(self, profile: RecordingProfile) -> None:
        profile.record_system_audio = self.system_card.toggle.isChecked()
        profile.audio_device = str(self.system_card.device_combo.currentData() or "default")
        profile.system_audio_volume = self.system_card.volume_slider.value()
        profile.record_mic_audio = self.mic_card.toggle.isChecked()
        profile.mic_device = str(self.mic_card.device_combo.currentData() or "default")
        profile.mic_volume = self.mic_card.volume_slider.value()

    def set_levels(self, system_level: float, mic_level: float) -> None:
        sys_gain = self.system_card.volume_slider.value() / 100.0
        mic_gain = self.mic_card.volume_slider.value() / 100.0
        self.system_card.meter.set_level(min(1.0, system_level * sys_gain))
        self.mic_card.meter.set_level(min(1.0, mic_level * mic_gain))
