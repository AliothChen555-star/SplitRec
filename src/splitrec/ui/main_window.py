"""SplitRec main window wiring preview, overlay, region list, quality panel and engine."""

from __future__ import annotations

import shutil
import threading
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QCheckBox,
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
from splitrec.platform.win.loopback import WasapiLoopbackRecorder
from splitrec.platform.win.monitors import QtScreenProvider
from splitrec.ui.border_flash import BorderFlashOverlay
from splitrec.ui.mini_bar import MiniBar
from splitrec.ui.preview_widget import PreviewWidget
from splitrec.ui.quality_panel import QualityPanel
from splitrec.ui.region_list import RegionListWidget
from splitrec.ui.region_overlay import RegionOverlay
from splitrec.ui.theme import make_icon


class MainWindow(QMainWindow):
    """Minimal main window following the vertical flow: Select -> Quality -> Record."""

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
        self.setMinimumWidth(468)
        self.resize(476, 680)

        self._config_path = config_path
        self._config = config if config is not None else load_config(config_path)
        self._screens = screen_provider or QtScreenProvider()
        self._excluder = WinCaptureExcluder()

        self._monitors: list[MonitorInfo] = self._screens.list_monitors()
        if not self._monitors:
            self._monitors = [MonitorInfo("default", "显示器 1 · 1920×1080", 1920, 1080, 1.0, 0)]
        self._monitor: MonitorInfo = self._pick_initial_monitor()
        self._regions: list[Region] = self._config.get_regions(self._monitor.id)
        self._selected_id: str | None = self._regions[0].id if self._regions else None

        self._overlay: RegionOverlay | None = None
        self._border_flash = BorderFlashOverlay(self._excluder)
        self._mini_bar = MiniBar(self._excluder)
        self._mini_bar.stop_requested.connect(self.stop_recording)
        self._mini_bar.peek_borders_requested.connect(self._flash_current_borders)

        self._engine: FfmpegEngine | None = None
        self._recording = False
        self._last_saved_dir: Path | None = None
        self._countdown_left = 0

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
        if enable_live_preview:
            self._preview_timer.start()
            QTimer.singleShot(100, self._refresh_preview_snapshot)

    def _pick_initial_monitor(self) -> MonitorInfo:
        for m in self._monitors:
            if m.id == self._config.selected_monitor_id:
                return m
        return self._monitors[0]

    def _build_ui(self) -> None:
        central = QWidget(self)
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(16, 12, 16, 16)
        root.setSpacing(12)

        # 1. Header: red brand dot + title + monitor picker
        header = QHBoxLayout()
        header.setSpacing(8)
        dot = QLabel(self)
        dot.setFixedSize(10, 10)
        dot.setStyleSheet("background: #E53935; border-radius: 5px;")
        header.addWidget(dot)

        title = QLabel("SplitRec", self)
        title.setProperty("role", "title")
        header.addWidget(title)
        header.addStretch()

        self._cmb_monitor = QComboBox(self)
        self._cmb_monitor.setObjectName("monitor_selector")
        for m in self._monitors:
            self._cmb_monitor.addItem(m.name, m.id)
        idx = self._cmb_monitor.findData(self._monitor.id)
        self._cmb_monitor.setCurrentIndex(max(0, idx))
        self._cmb_monitor.currentIndexChanged.connect(self._on_monitor_changed)
        header.addWidget(self._cmb_monitor)
        root.addLayout(header)

        # 2. Preview + toolbar + region list
        self._preview = PreviewWidget(self)
        self._preview.region_selected.connect(self._on_region_selected)
        self._preview.pick_requested.connect(self.open_region_overlay)
        root.addWidget(self._preview)

        tools = QHBoxLayout()
        tools.setSpacing(8)
        self._btn_pick = QPushButton("框选区域", self)
        self._btn_pick.setObjectName("pick_regions_btn")
        self._btn_pick.setProperty("variant", "primary")
        self._btn_pick.setIcon(make_icon("crop", "#0F0F10", 15))
        self._btn_pick.clicked.connect(self.open_region_overlay)
        tools.addWidget(self._btn_pick)

        self._btn_tpl = QPushButton("分屏模板", self)
        self._btn_tpl.setObjectName("template_menu_btn")
        self._btn_tpl.setIcon(make_icon("grid", "#FFFFFF", 15))
        tpl_menu = QMenu(self._btn_tpl)
        for tid, label in [
            ("lr", "左右二分"),
            ("tb", "上下二分"),
            ("quad", "四宫格"),
            ("tri", "三栏"),
            ("portrait_9_16", "9:16 竖屏居中"),
            ("full", "整屏单区域"),
            ("clear", "清空区域"),
        ]:
            act = tpl_menu.addAction(label)
            act.triggered.connect(lambda _=False, t=tid: self.apply_split_template(t))
        self._btn_tpl.setMenu(tpl_menu)
        tools.addWidget(self._btn_tpl)
        tools.addStretch()
        root.addLayout(tools)

        self._region_list = RegionListWidget(self)
        self._region_list.region_selected.connect(self._on_region_selected)
        self._region_list.region_changed.connect(self._on_region_edited)
        self._region_list.region_deleted.connect(self._on_region_deleted)
        root.addWidget(self._region_list)

        root.addWidget(self._divider())

        # 3. Quality presets + comprehensive 5-tab Advanced Settings
        self._quality = QualityPanel(self._config.profile, self)
        self._quality.set_audio_devices(WasapiLoopbackRecorder.list_devices())
        self._quality.profile_changed.connect(self._on_profile_changed)
        self._quality.save_custom_preset_requested.connect(self._on_save_custom_preset)
        root.addWidget(self._quality)

        root.addWidget(self._divider())

        # 4. System sound toggle + output folder
        sound_row = QHBoxLayout()
        sound_row.setSpacing(8)
        self._chk_sound = QCheckBox("录制系统声音", self)
        self._chk_sound.setObjectName("system_sound_checkbox")
        self._chk_sound.setChecked(self._config.profile.record_system_audio)
        self._chk_sound.toggled.connect(self._on_sound_toggled)
        sound_row.addWidget(self._chk_sound)
        sound_row.addStretch()
        audio_ok = WasapiLoopbackRecorder.is_available()
        self._lbl_audio_note = QLabel(
            "WASAPI 就绪" if audio_ok else "未安装 PyAudioWPatch（仅录画面）", self
        )
        self._lbl_audio_note.setProperty("role", "muted")
        sound_row.addWidget(self._lbl_audio_note)
        root.addLayout(sound_row)

        out_row = QHBoxLayout()
        out_row.setSpacing(8)
        lbl_out = QLabel("保存到", self)
        lbl_out.setProperty("role", "secondary")
        out_row.addWidget(lbl_out)
        self._lbl_path = QLabel(self._config.output_dir, self)
        self._lbl_path.setObjectName("output_dir_label")
        self._lbl_path.setProperty("role", "mono")
        self._lbl_path.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        out_row.addWidget(self._lbl_path, 1)
        btn_dir = QPushButton("更改", self)
        btn_dir.setObjectName("choose_output_dir_btn")
        btn_dir.setIcon(make_icon("folder", "#FFFFFF", 14))
        btn_dir.clicked.connect(self._choose_output_dir)
        out_row.addWidget(btn_dir)
        root.addLayout(out_row)

        root.addWidget(self._divider())

        # 5. Primary red record button + hint
        rec_box = QVBoxLayout()
        rec_box.setAlignment(Qt.AlignmentFlag.AlignCenter)
        rec_box.setSpacing(8)
        self._btn_rec = QPushButton(self)
        self._btn_rec.setObjectName("record_btn")
        self._btn_rec.setAccessibleName("开始录制")
        self._btn_rec.setProperty("variant", "rec")
        self._btn_rec.clicked.connect(self.toggle_recording)
        rec_box.addWidget(self._btn_rec, alignment=Qt.AlignmentFlag.AlignCenter)

        self._lbl_rec_hint = QLabel("", self)
        self._lbl_rec_hint.setObjectName("record_hint")
        self._lbl_rec_hint.setProperty("role", "secondary")
        self._lbl_rec_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        rec_box.addWidget(self._lbl_rec_hint)
        root.addLayout(rec_box)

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
    def _sync_all_views(self) -> None:
        self._preview.set_monitor_size(self._monitor.width, self._monitor.height)
        self._preview.set_regions(self._regions, self._selected_id)
        self._region_list.set_regions(
            self._regions, self._selected_id, self._monitor.width, self._monitor.height
        )
        self._quality.set_regions(self._regions)

        has_regions = any(r.enabled for r in self._regions)
        self._btn_rec.setEnabled(has_regions and not self._recording)
        if self._recording:
            self._lbl_rec_hint.setText("正在录制中…")
        elif has_regions:
            self._lbl_rec_hint.setText(f"开始录制 · {self._config.hotkey_record}")
        else:
            self._lbl_rec_hint.setText("先框选至少一个区域")

    def _persist(self) -> None:
        self._config.selected_monitor_id = self._monitor.id
        self._config.set_regions(self._monitor.id, self._regions)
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
        for m in self._monitors:
            if m.id == mon_id:
                self._monitor = m
                break
        self._regions = self._config.get_regions(self._monitor.id)
        self._selected_id = self._regions[0].id if self._regions else None
        self._sync_all_views()
        self._refresh_preview_snapshot()
        self._persist()

    def _on_region_selected(self, region_id: str) -> None:
        self._selected_id = region_id
        self._sync_all_views()

    def _on_region_edited(self, updated: Region) -> None:
        for i, r in enumerate(self._regions):
            if r.id == updated.id:
                self._regions[i] = updated
                break
        self._preview.set_regions(self._regions, self._selected_id)
        self._quality.set_regions(self._regions)
        self._persist()

    def _on_region_deleted(self, region_id: str) -> None:
        self._regions = [r for r in self._regions if r.id != region_id]
        for i, r in enumerate(self._regions):
            r.index = i + 1
        if self._selected_id == region_id:
            self._selected_id = self._regions[0].id if self._regions else None
        self._sync_all_views()
        self._persist()

    def apply_split_template(self, template_id: str) -> None:
        self._regions = apply_template(template_id, self._monitor.width, self._monitor.height)
        self._selected_id = self._regions[0].id if self._regions else None
        self._sync_all_views()
        self._persist()

    def open_region_overlay(self) -> None:
        if self._recording:
            return
        screen = self._screens.find_qscreen(self._monitor.id)
        if screen is None:
            return
        self.hide()
        # Let hide paint settle before grabbing the frozen screenshot
        QTimer.singleShot(120, lambda: self._launch_overlay(screen))

    def _launch_overlay(self, screen: Any) -> None:
        ov = RegionOverlay(screen, existing=self._regions)
        ov.confirmed.connect(self._on_overlay_confirmed)
        ov.cancelled.connect(self._on_overlay_cancelled)
        self._overlay = ov
        ov.show()

    def _on_overlay_confirmed(self, regions: list[Region]) -> None:
        self._overlay = None
        self._regions = regions
        self._selected_id = regions[0].id if regions else None
        self._sync_all_views()
        self._persist()
        self._activate_window()

    def _on_overlay_cancelled(self) -> None:
        self._overlay = None
        self._activate_window()

    def _on_profile_changed(self, profile: RecordingProfile) -> None:
        self._config.profile = profile
        self._persist()

    def _on_sound_toggled(self, checked: bool) -> None:
        prof = self._quality.profile()
        prof.record_system_audio = checked
        self._quality.set_regions(self._regions)
        self._persist()

    def _on_save_custom_preset(self, profile: RecordingProfile) -> None:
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
        self._preview_timer.stop()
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
        )
        self._mini_bar.set_region_count(sum(1 for r in self._regions if r.enabled))
        self._mini_bar.set_elapsed(0)

        def _worker_start() -> None:
            try:
                assert self._engine is not None
                self._engine.start(cfg)
            except Exception as exc:  # noqa: BLE001
                self._sig_engine_error.emit(str(exc))

        threading.Thread(target=_worker_start, daemon=True).start()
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
        screen = self._screens.find_qscreen(self._monitor.id)
        if screen is not None:
            self._border_flash.flash(screen, self._regions)

    def _check_disk_space_during_recording(self) -> None:
        if self._recording and not self._has_enough_disk_space():
            self._notify("磁盘空间不足", "已自动停止录制并保存当前文件")
            self.stop_recording()

    def stop_recording(self) -> None:
        if not self._recording or self._engine is None:
            return
        self._disk_timer.stop()
        self._mini_bar.hide()
        self._lbl_rec_hint.setText("正在保存视频…")
        engine = self._engine

        def _worker_stop() -> None:
            try:
                outputs = engine.stop()
                self._sig_recording_finished.emit(outputs)
            except Exception as exc:  # noqa: BLE001
                self._sig_engine_error.emit(str(exc))

        threading.Thread(target=_worker_stop, daemon=True).start()

    def _on_engine_state(self, state: EngineState) -> None:
        if state == EngineState.FINALIZING:
            self._lbl_rec_hint.setText("正在封装 MP4…")

    def _on_engine_progress(self, progress: RecordingProgress) -> None:
        self._mini_bar.set_elapsed(progress.elapsed_seconds)

    def _on_engine_error(self, message: str) -> None:
        self._recording = False
        self._disk_timer.stop()
        self._mini_bar.hide()
        self._activate_window()
        self._sync_all_views()
        QMessageBox.critical(self, "录制出错", message)

    def _on_recording_finished(self, outputs: list[Path]) -> None:
        self._recording = False
        self._engine = None
        if outputs:
            self._last_saved_dir = outputs[0].parent
            self._notify("SplitRec", f"已保存 {len(outputs)} 个视频（点击打开文件夹）")
        self._activate_window()
        self._sync_all_views()
        self._preview_timer.start()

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
        if self._recording:
            self.stop_recording()
        self._persist()
        self._tray.hide()
        super().closeEvent(event)
