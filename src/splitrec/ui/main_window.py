"""SplitRec main window: stable layout, ToggleSwitch, and multi-monitor simultaneous capture."""

from __future__ import annotations

import shutil
import threading
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

from splitrec.core.config import AppConfig, load_config, save_config
from splitrec.core.models import MonitorInfo, RecordingProfile, Region
from splitrec.core.templates import apply_template
from splitrec.engine.base import EngineState, RecordingProgress, SessionConfig
from splitrec.engine.ffmpeg_engine import FfmpegEngine
from splitrec.platform.win.capture_exclude import WinCaptureExcluder
from splitrec.platform.win.loopback import (
    MicAudioRecorder,
    MicLevelMonitor,
    WasapiLevelMonitor,
    WasapiLoopbackRecorder,
)
from splitrec.platform.win.monitors import QtScreenProvider
from splitrec.ui.audio_panel import AudioPanel
from splitrec.ui.border_flash import BorderFlashOverlay
from splitrec.ui.mini_bar import MiniBar
from splitrec.ui.preview_widget import PreviewWidget
from splitrec.ui.quality_panel import QualityPanel
from splitrec.ui.region_list import RegionListWidget
from splitrec.ui.region_overlay import RegionOverlay
from splitrec.ui.theme import make_icon


class MainWindow(QMainWindow):
    """Minimal main window: fixed header + scrollable body + pinned bottom record dock."""

    _sig_engine_state = Signal(object)
    _sig_engine_progress = Signal(object)
    _sig_engine_error = Signal(str)
    _sig_recording_finished = Signal(list)

    def __init__(
        self,
        config: AppConfig | None = None,
        config_path: Path | None = None,
        screen_provider: QtScreenProvider | None = None,
        enable_live_preview: bool = True,
    ) -> None:
        super().__init__()
        self.setObjectName("main_window")
        self.setWindowTitle("SplitRec")
        self.setMinimumSize(500, 620)
        self.resize(540, 820)

        self._config_path = config_path
        self._config = config if config is not None else load_config(config_path)
        self._screens = screen_provider or QtScreenProvider()
        self._excluder = WinCaptureExcluder()

        self._monitors: list[MonitorInfo] = self._screens.list_monitors()
        if not self._monitors:
            self._monitors = [MonitorInfo("default", "显示器 1 · 1920×1080", 1920, 1080, 1.0, 0)]
        self._monitors_by_id: dict[str, MonitorInfo] = {m.id: m for m in self._monitors}
        self._monitor: MonitorInfo = self._pick_initial_monitor()

        # Unified region list across ALL connected monitors
        self._regions: list[Region] = self._config.get_all_regions([m.id for m in self._monitors])
        self._selected_id: str | None = self._regions[0].id if self._regions else None

        self._overlay: RegionOverlay | None = None
        self._border_flashes: list[BorderFlashOverlay] = []
        self._mini_bar = MiniBar(self._excluder)
        self._mini_bar.stop_requested.connect(self.stop_recording)
        self._mini_bar.peek_borders_requested.connect(self._flash_current_borders)

        self._engine: FfmpegEngine | None = None
        self._recording = False
        self._stopping = False
        self._close_after_save = False
        self._start_thread: threading.Thread | None = None
        self._stop_thread: threading.Thread | None = None
        self._last_saved_dir: Path | None = None
        self._countdown_left = 0
        self._enable_live_preview = enable_live_preview
        self._sys_level_monitor = WasapiLevelMonitor()
        self._mic_level_monitor = MicLevelMonitor()
        self._monitored_sys_key: tuple[bool, str] = (False, "")
        self._monitored_mic_key: tuple[bool, str] = (False, "")

        self._sig_engine_state.connect(self._on_engine_state)
        self._sig_engine_progress.connect(self._on_engine_progress)
        self._sig_engine_error.connect(self._on_engine_error)
        self._sig_recording_finished.connect(self._on_recording_finished)

        self._build_ui()
        self._setup_tray()
        self._sync_all_views()

        self._countdown_timer = QTimer(self)
        self._countdown_timer.setInterval(1000)
        self._countdown_timer.timeout.connect(self._countdown_tick)

        self._disk_timer = QTimer(self)
        self._disk_timer.setInterval(10_000)
        self._disk_timer.timeout.connect(self._check_disk_space_during_recording)

        self._preview_timer = QTimer(self)
        self._preview_timer.setInterval(700)
        self._preview_timer.timeout.connect(self._refresh_preview_snapshot)

        self._meter_timer = QTimer(self)
        self._meter_timer.setInterval(60)
        self._meter_timer.timeout.connect(self._tick_audio_meter)

        if enable_live_preview:
            self._preview_timer.start()
            QTimer.singleShot(100, self._refresh_preview_snapshot)
            self._sync_audio_monitor()

    def _pick_initial_monitor(self) -> MonitorInfo:
        for m in self._monitors:
            if m.id == self._config.selected_monitor_id:
                return m
        return self._monitors[0]

    def _build_ui(self) -> None:
        central = QWidget(self)
        self.setCentralWidget(central)
        outer = QVBoxLayout(central)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # ---- 1. Fixed Header ----
        header_bar = QWidget(central)
        header_bar.setFixedHeight(48)
        header = QHBoxLayout(header_bar)
        header.setContentsMargins(16, 8, 16, 8)
        header.setSpacing(8)

        dot = QLabel(header_bar)
        dot.setFixedSize(10, 10)
        dot.setStyleSheet("background: #E53935; border-radius: 5px;")
        header.addWidget(dot)

        title = QLabel("SplitRec", header_bar)
        title.setProperty("role", "title")
        header.addWidget(title)
        header.addStretch()

        self._cmb_monitor = QComboBox(header_bar)
        self._cmb_monitor.setObjectName("monitor_selector")
        self._cmb_monitor.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self._cmb_monitor.setMinimumContentsLength(16)
        self._cmb_monitor.setMinimumWidth(210)
        for m in self._monitors:
            self._cmb_monitor.addItem(m.name, m.id)
        idx = self._cmb_monitor.findData(self._monitor.id)
        self._cmb_monitor.setCurrentIndex(max(0, idx))
        self._cmb_monitor.currentIndexChanged.connect(self._on_monitor_changed)
        header.addWidget(self._cmb_monitor)
        outer.addWidget(header_bar)
        outer.addWidget(self._divider())

        # ---- 2. Scrollable Middle Body (prevents vertical window stretching) ----
        scroll = QScrollArea(central)
        scroll.setObjectName("main_body_scroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        body = QWidget(scroll)
        root = QVBoxLayout(body)
        root.setContentsMargins(16, 12, 16, 12)
        root.setSpacing(10)

        self._preview = PreviewWidget(body)
        self._preview.region_selected.connect(self._on_region_selected)
        self._preview.pick_requested.connect(self.open_region_overlay)
        root.addWidget(self._preview)

        tools = QHBoxLayout()
        tools.setSpacing(8)
        self._btn_pick = QPushButton("框选区域", body)
        self._btn_pick.setObjectName("pick_regions_btn")
        self._btn_pick.setProperty("variant", "primary")
        self._btn_pick.setIcon(make_icon("crop", "#0F0F10", 15))
        self._btn_pick.clicked.connect(self.open_region_overlay)
        tools.addWidget(self._btn_pick)

        self._btn_tpl = QPushButton("分屏模板", body)
        self._btn_tpl.setObjectName("template_menu_btn")
        self._btn_tpl.setIcon(make_icon("grid", "#FFFFFF", 15))
        tpl_menu = QMenu(self._btn_tpl)
        for tid, label in [
            ("lr", "当前屏 · 左右二分"),
            ("tb", "当前屏 · 上下二分"),
            ("quad", "当前屏 · 四宫格"),
            ("tri", "当前屏 · 三栏"),
            ("portrait_9_16", "当前屏 · 9:16 竖屏居中"),
            ("full", "当前屏 · 整屏单区域"),
        ]:
            act = tpl_menu.addAction(label)
            act.triggered.connect(lambda _=False, t=tid: self.apply_split_template(t))
        tpl_menu.addSeparator()
        act_clear_cur = tpl_menu.addAction("清空当前屏区域")
        act_clear_cur.triggered.connect(lambda: self.apply_split_template("clear"))
        act_clear_all = tpl_menu.addAction("清空全部显示器区域")
        act_clear_all.triggered.connect(self.clear_all_regions)
        self._btn_tpl.setMenu(tpl_menu)
        tools.addWidget(self._btn_tpl)
        tools.addStretch()

        self._lbl_region_summary = QLabel("", body)
        self._lbl_region_summary.setObjectName("region_summary_label")
        self._lbl_region_summary.setProperty("role", "muted")
        tools.addWidget(self._lbl_region_summary)
        root.addLayout(tools)

        self._region_list = RegionListWidget(body)
        self._region_list.region_selected.connect(self._on_region_selected)
        self._region_list.region_changed.connect(self._on_region_edited)
        self._region_list.region_deleted.connect(self._on_region_deleted)
        root.addWidget(self._region_list)

        root.addWidget(self._divider())

        self._quality = QualityPanel(self._config.profile, body)
        self._quality.profile_changed.connect(self._on_profile_changed)
        self._quality.save_custom_preset_requested.connect(self._on_save_custom_preset)
        root.addWidget(self._quality)

        root.addWidget(self._divider())

        # Dual-channel audio panel (System Sound + Microphone with device picker, volume & meters)
        self._audio_panel = AudioPanel(body)
        self._refresh_audio_devices()
        self._audio_panel.load_from_profile(self._config.profile)
        self._audio_panel.audio_changed.connect(self._on_audio_changed)
        self._audio_panel.refresh_devices_requested.connect(self._refresh_audio_devices)
        root.addWidget(self._audio_panel)

        # Output folder row
        out_row = QHBoxLayout()
        out_row.setSpacing(8)
        ico_dir = QLabel(body)
        ico_dir.setPixmap(make_icon("folder", "#A0A0A8", 15).pixmap(15, 15))
        ico_dir.setFixedSize(16, 16)
        out_row.addWidget(ico_dir)

        self._lbl_path = QLabel(self._config.output_dir, body)
        self._lbl_path.setObjectName("output_dir_label")
        self._lbl_path.setProperty("role", "mono")
        self._lbl_path.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        out_row.addWidget(self._lbl_path, 1)

        btn_dir = QPushButton("更改", body)
        btn_dir.setObjectName("choose_output_dir_btn")
        btn_dir.clicked.connect(self._choose_output_dir)
        out_row.addWidget(btn_dir)
        root.addLayout(out_row)

        root.addStretch()
        scroll.setWidget(body)
        outer.addWidget(scroll, 1)

        # ---- 3. Pinned Bottom Record Dock ----
        outer.addWidget(self._divider())
        dock = QWidget(central)
        dock.setFixedHeight(108)
        rec_box = QVBoxLayout(dock)
        rec_box.setContentsMargins(16, 12, 16, 12)
        rec_box.setAlignment(Qt.AlignmentFlag.AlignCenter)
        rec_box.setSpacing(6)

        self._btn_rec = QPushButton(dock)
        self._btn_rec.setObjectName("record_btn")
        self._btn_rec.setAccessibleName("开始录制")
        self._btn_rec.setProperty("variant", "rec")
        self._btn_rec.clicked.connect(self.toggle_recording)
        rec_box.addWidget(self._btn_rec, alignment=Qt.AlignmentFlag.AlignCenter)

        self._lbl_rec_hint = QLabel("", dock)
        self._lbl_rec_hint.setObjectName("record_hint")
        self._lbl_rec_hint.setProperty("role", "secondary")
        self._lbl_rec_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        rec_box.addWidget(self._lbl_rec_hint)
        outer.addWidget(dock)

    def _divider(self) -> QFrame:
        line = QFrame(self)
        line.setProperty("role", "divider")
        return line

    def _setup_tray(self) -> None:
        self._tray = QSystemTrayIcon(make_icon("crop", "#E53935", 24), self)
        self._tray.messageClicked.connect(self._open_last_saved_folder)
        menu = QMenu()
        menu.addAction("显示主窗口", self._activate_window)
        menu.addAction("开始 / 停止录制", self.toggle_recording)
        menu.addSeparator()
        menu.addAction("退出", self.close)
        self._tray.setContextMenu(menu)
        if QSystemTrayIcon.isSystemTrayAvailable():
            self._tray.show()

    def _activate_window(self) -> None:
        self.showNormal()
        self.activateWindow()
        self.raise_()

    # ---- synchronization ----
    def _reindex_regions(self) -> None:
        for i, r in enumerate(self._regions):
            r.index = i + 1
            if not r.monitor_id:
                r.monitor_id = self._monitor.id

    def _regions_on_monitor(self, monitor_id: str) -> list[Region]:
        return [r for r in self._regions if (r.monitor_id or self._monitor.id) == monitor_id]

    def _active_monitor_count(self) -> int:
        return len({r.monitor_id or self._monitor.id for r in self._regions if r.enabled})

    def _sync_all_views(self) -> None:
        self._reindex_regions()
        cur_mon_regions = self._regions_on_monitor(self._monitor.id)

        self._preview.set_monitor_size(self._monitor.width, self._monitor.height)
        self._preview.set_regions(
            cur_mon_regions, self._selected_id, total_region_count=len(self._regions)
        )
        self._region_list.set_regions(
            self._regions,
            self._selected_id,
            self._monitors_by_id,
            fallback_w=self._monitor.width,
            fallback_h=self._monitor.height,
        )
        self._quality.set_regions(self._regions)

        enabled_count = sum(1 for r in self._regions if r.enabled)
        mon_count = self._active_monitor_count()
        if enabled_count == 0:
            self._lbl_region_summary.setText("")
        elif mon_count > 1:
            self._lbl_region_summary.setText(f"{mon_count} 屏 · 共 {enabled_count} 个区域")
        else:
            self._lbl_region_summary.setText(f"共 {enabled_count} 个区域")

        self._btn_rec.setEnabled(enabled_count > 0 and not self._recording)
        if self._recording:
            self._lbl_rec_hint.setText("正在录制中…")
        elif enabled_count > 0:
            if mon_count > 1:
                scope = f"{mon_count} 屏共 {enabled_count} 个区域"
            else:
                scope = f"{enabled_count} 个区域"
            self._lbl_rec_hint.setText(f"开始录制 · {self._config.hotkey_record}（{scope}）")
        else:
            self._lbl_rec_hint.setText("先框选至少一个区域")

    def _persist(self) -> None:
        self._config.selected_monitor_id = self._monitor.id
        self._config.set_all_regions([m.id for m in self._monitors], self._regions)
        self._config.profile = self._quality.profile()
        save_config(self._config, self._config_path)

    def _refresh_preview_snapshot(self) -> None:
        if self._recording or not self.isVisible():
            return
        screen = self._screens.find_qscreen(self._monitor.id)
        if screen is not None:
            self._preview.set_snapshot(screen.grabWindow(0))

    # ---- slots ----
    def _on_monitor_changed(self, _idx: int) -> None:
        mon_id = str(self._cmb_monitor.currentData())
        if mon_id in self._monitors_by_id:
            self._monitor = self._monitors_by_id[mon_id]
        self._sync_all_views()
        self._refresh_preview_snapshot()
        self._persist()

    def _on_region_selected(self, region_id: str) -> None:
        self._selected_id = region_id
        # Switch preview automatically if the clicked region lives on another monitor
        for r in self._regions:
            if r.id == region_id and r.monitor_id and r.monitor_id != self._monitor.id:
                idx = self._cmb_monitor.findData(r.monitor_id)
                if idx >= 0:
                    self._cmb_monitor.setCurrentIndex(idx)
                    return
        self._sync_all_views()

    def _on_region_edited(self, updated: Region) -> None:
        for i, r in enumerate(self._regions):
            if r.id == updated.id:
                self._regions[i] = updated
                break
        self._preview.set_regions(
            self._regions_on_monitor(self._monitor.id),
            self._selected_id,
            total_region_count=len(self._regions),
        )
        self._quality.set_regions(self._regions)
        self._persist()

    def _on_region_deleted(self, region_id: str) -> None:
        self._regions = [r for r in self._regions if r.id != region_id]
        if self._selected_id == region_id:
            self._selected_id = self._regions[0].id if self._regions else None
        self._sync_all_views()
        self._persist()

    def apply_split_template(self, template_id: str) -> None:
        """Apply template to the currently selected monitor while preserving other monitors."""
        others = [
            r for r in self._regions if (r.monitor_id or self._monitor.id) != self._monitor.id
        ]
        created = apply_template(
            template_id,
            self._monitor.width,
            self._monitor.height,
            monitor_id=self._monitor.id,
        )
        self._regions = others + created
        self._selected_id = created[0].id if created else (others[0].id if others else None)
        self._sync_all_views()
        self._persist()

    def clear_all_regions(self) -> None:
        self._regions = []
        self._selected_id = None
        self._sync_all_views()
        self._persist()

    def open_region_overlay(self) -> None:
        if self._recording:
            return
        screen = self._screens.find_qscreen(self._monitor.id)
        if screen is None:
            return
        self.hide()
        QTimer.singleShot(120, lambda: self._launch_overlay(screen, self._monitor.id))

    def _launch_overlay(self, screen: Any, monitor_id: str) -> None:
        cur_regions = self._regions_on_monitor(monitor_id)
        ov = RegionOverlay(screen, existing=cur_regions, monitor_id=monitor_id)
        ov.confirmed.connect(lambda regs: self._on_overlay_confirmed(monitor_id, regs))
        ov.cancelled.connect(self._on_overlay_cancelled)
        self._overlay = ov
        ov.show()

    def _on_overlay_confirmed(self, monitor_id: str, new_for_mon: list[Region]) -> None:
        self._overlay = None
        others = [r for r in self._regions if (r.monitor_id or self._monitor.id) != monitor_id]
        used_names = {(r.name or "").lower() for r in others}
        next_num = len(others) + 1
        for r in new_for_mon:
            r.monitor_id = monitor_id
            if not r.name or r.name.lower() in used_names:
                while f"区域{next_num}".lower() in used_names:
                    next_num += 1
                r.name = f"区域{next_num}"
                next_num += 1
            used_names.add(r.name.lower())
        self._regions = others + new_for_mon
        self._selected_id = new_for_mon[0].id if new_for_mon else (others[0].id if others else None)
        self._sync_all_views()
        self._persist()
        self._activate_window()

    def _on_overlay_cancelled(self) -> None:
        self._overlay = None
        self._activate_window()

    def _on_profile_changed(self, profile: RecordingProfile) -> None:
        self._config.profile = profile
        self._audio_panel.load_from_profile(profile)
        self._sync_audio_monitor()
        self._persist()

    def _refresh_audio_devices(self) -> None:
        sys_devs = WasapiLoopbackRecorder.list_devices()
        mic_devs = MicAudioRecorder.list_devices()
        self._audio_panel.set_devices(sys_devs, mic_devs, self._quality.profile())

    def _on_audio_changed(self) -> None:
        prof = self._quality.profile()
        self._audio_panel.write_to_profile(prof)
        self._sync_audio_monitor()
        self._quality.set_regions(self._regions)
        self._persist()

    def _sync_audio_monitor(self) -> None:
        can_monitor = (
            self._enable_live_preview
            and not self._recording
            and WasapiLoopbackRecorder.is_available()
        )
        prof = self._quality.profile()
        want_sys = (can_monitor and prof.record_system_audio, prof.audio_device)
        want_mic = (can_monitor and prof.record_mic_audio, prof.mic_device)

        if want_sys != self._monitored_sys_key:
            self._monitored_sys_key = want_sys
            if want_sys[0]:
                self._sys_level_monitor.start(want_sys[1])
            else:
                self._sys_level_monitor.stop()

        if want_mic != self._monitored_mic_key:
            self._monitored_mic_key = want_mic
            if want_mic[0]:
                self._mic_level_monitor.start(want_mic[1])
            else:
                self._mic_level_monitor.stop()

        if want_sys[0] or want_mic[0]:
            if not self._meter_timer.isActive():
                self._meter_timer.start()
        else:
            self._meter_timer.stop()
            self._audio_panel.set_levels(0.0, 0.0)

    def _tick_audio_meter(self) -> None:
        self._audio_panel.set_levels(
            self._sys_level_monitor.read_level(),
            self._mic_level_monitor.read_level(),
        )

    def _on_save_custom_preset(self, _profile: RecordingProfile) -> None:
        name, ok = QInputDialog.getText(self, "另存为我的预设", "预设名称：")
        if ok and name.strip():
            self._config.custom_presets[name.strip()] = self._config.to_dict()["profile"]
            self._persist()
            self._notify("SplitRec", f"已保存预设「{name.strip()}」")

    def _choose_output_dir(self) -> None:
        chosen = QFileDialog.getExistingDirectory(self, "选择输出目录", self._config.output_dir)
        if chosen:
            self._config.output_dir = chosen
            self._lbl_path.setText(chosen)
            self._persist()

    # ---- recording lifecycle ----
    def toggle_recording(self) -> None:
        if self._stopping:
            return
        if self._recording:
            self.stop_recording()
        else:
            self.start_recording()

    def _has_enough_disk_space(self) -> bool:
        min_gb = self._quality.profile().min_free_disk_gb
        if min_gb <= 0:
            return True
        out = Path(self._config.output_dir)
        probe_dir = out if out.exists() else out.parent
        try:
            free_gb = shutil.disk_usage(probe_dir).free / (1024**3)
            return free_gb >= min_gb
        except OSError:
            return True

    def start_recording(self) -> None:
        if self._recording or not any(r.enabled for r in self._regions):
            return
        if not self._has_enough_disk_space():
            min_gb = self._quality.profile().min_free_disk_gb
            QMessageBox.warning(
                self,
                "磁盘空间不足",
                f"输出目录剩余空间低于 {min_gb:.0f} GB，请清理空间或更换目录。",
            )
            return
        cd = self._quality.profile().countdown_seconds
        if cd > 0:
            self._countdown_left = cd
            self._btn_rec.setEnabled(False)
            self._lbl_rec_hint.setText(f"{self._countdown_left} 秒后开始录制…")
            self._countdown_timer.start()
            return
        self._begin_engine_session()

    def _countdown_tick(self) -> None:
        self._countdown_left -= 1
        if self._countdown_left <= 0:
            self._countdown_timer.stop()
            self._begin_engine_session()
        else:
            self._lbl_rec_hint.setText(f"{self._countdown_left} 秒后开始录制…")

    def _begin_engine_session(self) -> None:
        self._recording = True
        self._stopping = False
        self._preview_timer.stop()
        self._sync_audio_monitor()
        self._sync_all_views()

        cache_path = (
            self._config_path.parent / "encoder_probe.json" if self._config_path else None
        )
        try:
            self._engine = FfmpegEngine(
                ffmpeg_path=self._config.ffmpeg_path or None,
                probe_cache_path=cache_path,
                on_state=self._sig_engine_state.emit,
                on_progress=self._sig_engine_progress.emit,
                on_error=self._sig_engine_error.emit,
            )
        except FileNotFoundError as exc:
            self._recording = False
            self._sync_all_views()
            QMessageBox.critical(self, "未找到 FFmpeg", str(exc))
            return

        cfg = SessionConfig(
            monitor=self._monitor,
            regions=list(self._regions),
            profile=self._quality.profile(),
            output_dir=Path(self._config.output_dir),
            monitors=dict(self._monitors_by_id),
        )
        self._mini_bar.set_region_count(sum(1 for r in self._regions if r.enabled))
        self._mini_bar.set_elapsed(0)

        engine = self._engine
        engine.arm()

        def _worker_start() -> None:
            try:
                engine.start(cfg)
            except Exception as exc:  # noqa: BLE001
                if not engine._error_notified:
                    self._sig_engine_error.emit(str(exc))

        self._start_thread = threading.Thread(target=_worker_start, daemon=True)
        self._start_thread.start()
        self.hide()
        self._position_and_show_mini_bar()
        if self._quality.profile().flash_border_on_start:
            self._flash_current_borders()
        self._disk_timer.start()

    def _position_and_show_mini_bar(self) -> None:
        screen = self._screens.find_qscreen(self._monitor.id)
        if screen is not None:
            g = screen.availableGeometry()
            x = g.left() + (g.width() - self._mini_bar.width()) // 2
            y = g.bottom() - self._mini_bar.height() - 28
            self._mini_bar.move(x, y)
        self._mini_bar.show()

    def _flash_current_borders(self) -> None:
        """Flash red borders simultaneously on every monitor that has enabled regions."""
        for old in self._border_flashes:
            old.hide()
            old.deleteLater()
        self._border_flashes.clear()

        grouped: dict[str, list[Region]] = {}
        for r in self._regions:
            if r.enabled:
                mid = r.monitor_id or self._monitor.id
                grouped.setdefault(mid, []).append(r)

        for mid, regs in grouped.items():
            screen = self._screens.find_qscreen(mid)
            mon = self._monitors_by_id.get(mid)
            if screen is not None:
                ov = BorderFlashOverlay(self._excluder)
                phys = (mon.width, mon.height) if mon is not None else None
                ov.flash(screen, regs, phys_size=phys)
                self._border_flashes.append(ov)

    def _check_disk_space_during_recording(self) -> None:
        if self._recording and not self._has_enough_disk_space():
            self._notify("磁盘空间不足", "已自动停止录制并保存当前文件")
            self.stop_recording()

    def stop_recording(self) -> None:
        if not self._recording or self._stopping or self._engine is None:
            return
        self._stopping = True
        self._disk_timer.stop()
        self._lbl_rec_hint.setText(
            "正在保存视频，完成后将自动退出…" if self._close_after_save else "正在保存视频…"
        )
        self._btn_rec.setEnabled(False)
        # Keep MainWindow visible BEFORE hiding MiniBar so Qt never fires lastWindowClosed mid-save.
        if not self.isVisible():
            self._activate_window()
        self._mini_bar.hide()
        engine = self._engine

        def _worker_stop() -> None:
            try:
                outputs = engine.stop()
                self._sig_recording_finished.emit(outputs)
            except Exception as exc:  # noqa: BLE001
                if not engine._error_notified:
                    self._sig_engine_error.emit(str(exc))

        self._stop_thread = threading.Thread(target=_worker_stop, daemon=False)
        self._stop_thread.start()

    def _on_engine_state(self, state: EngineState) -> None:
        if state == EngineState.FINALIZING:
            if self._close_after_save:
                self._lbl_rec_hint.setText("正在保存视频，完成后将自动退出…")
            else:
                self._lbl_rec_hint.setText("正在封装 MP4…")

    def _on_engine_progress(self, progress: RecordingProgress) -> None:
        self._mini_bar.set_elapsed(progress.elapsed_seconds)

    def _on_engine_error(self, message: str) -> None:
        self._recording = False
        self._stopping = False
        self._engine = None
        self._disk_timer.stop()
        self._mini_bar.hide()
        if self._close_after_save:
            self._notify("SplitRec 录制出错", message)
            QTimer.singleShot(0, self.close)
            return
        self._activate_window()
        self._sync_all_views()
        self._sync_audio_monitor()
        QMessageBox.critical(self, "录制出错", message)

    def _on_recording_finished(self, outputs: list[Path]) -> None:
        self._recording = False
        self._stopping = False
        self._engine = None
        if outputs:
            self._last_saved_dir = outputs[0].parent
            self._notify("SplitRec", f"已保存 {len(outputs)} 个视频（点击打开文件夹）")
        if self._close_after_save:
            QTimer.singleShot(0, self.close)
            return
        self._activate_window()
        self._sync_all_views()
        if self._enable_live_preview:
            self._preview_timer.start()
        self._sync_audio_monitor()

    def _notify(self, title: str, text: str) -> None:
        if self._tray.isVisible():
            self._tray.showMessage(title, text, QSystemTrayIcon.MessageIcon.Information, 4500)

    def _open_last_saved_folder(self) -> None:
        target = self._last_saved_dir or Path(self._config.output_dir)
        if target.exists():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(target)))

    def showEvent(self, event) -> None:  # type: ignore[override]
        super().showEvent(event)
        self._excluder.exclude_window(self)

    def closeEvent(self, event) -> None:  # type: ignore[override]
        self._meter_timer.stop()
        self._sys_level_monitor.stop()
        self._mic_level_monitor.stop()
        if self._recording and not self._stopping:
            self._close_after_save = True
            self.stop_recording()
            self._lbl_rec_hint.setText("正在保存视频，完成后将自动退出…")
            self._btn_rec.setEnabled(False)
            event.ignore()
            return
        if self._stopping or (self._stop_thread is not None and self._stop_thread.is_alive()):
            self._close_after_save = True
            self._lbl_rec_hint.setText("正在保存视频，完成后将自动退出…")
            self._btn_rec.setEnabled(False)
            event.ignore()
            if not self._stopping:
                QTimer.singleShot(50, self.close)
            return
        for ov in self._border_flashes:
            ov.close()
        self._persist()
        self._tray.hide()
        super().closeEvent(event)
