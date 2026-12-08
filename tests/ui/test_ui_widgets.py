"""Offscreen pytest-qt tests for M2 RegionOverlay, M3 MainWindow, and M4 BorderFlash/MiniBar."""

from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtGui import QColor, QPixmap
from PySide6.QtWidgets import QComboBox, QLabel, QPushButton, QSlider, QSpinBox, QTabWidget

from splitrec.core.config import AppConfig
from splitrec.core.models import MonitorInfo, QualityLevel, Region
from splitrec.platform.win.hotkeys import parse_shortcut
from splitrec.ui.border_flash import BorderFlashOverlay
from splitrec.ui.main_window import MainWindow
from splitrec.ui.mini_bar import MiniBar
from splitrec.ui.preview_widget import PreviewWidget
from splitrec.ui.region_overlay import RegionOverlay
from splitrec.ui.widgets import AudioLevelMeter, ToggleSwitch


class FakeScreen:
    def __init__(self, dpr: float, w: int, h: int) -> None:
        self._dpr = dpr
        self._w = w
        self._h = h

    def devicePixelRatio(self) -> float:
        return self._dpr

    def geometry(self) -> QRect:
        return QRect(0, 0, round(self._w / self._dpr), round(self._h / self._dpr))

    def availableGeometry(self) -> QRect:
        return self.geometry()

    def grabWindow(self, _wid: int) -> QPixmap:
        pm = QPixmap(self._w, self._h)
        pm.fill(QColor("#223344"))
        pm.setDevicePixelRatio(self._dpr)
        return pm


class FakeScreenProvider:
    def __init__(self, dpr: float = 1.5, w: int = 1920, h: int = 1080, dual: bool = False) -> None:
        self._screens = {"fake0": FakeScreen(dpr, w, h)}
        self._mons = [MonitorInfo("fake0", f"显示器 1 · {w}×{h}", w, h, dpr, 0)]
        if dual:
            self._screens["fake1"] = FakeScreen(1.0, 2560, 1440)
            self._mons.append(MonitorInfo("fake1", "显示器 2 · 2560×1440", 2560, 1440, 1.0, 1))

    def list_monitors(self) -> list[MonitorInfo]:
        return list(self._mons)

    def find_qscreen(self, monitor_id: str) -> FakeScreen:
        return self._screens.get(monitor_id, self._screens["fake0"])


class NoOpExcluder:
    def exclude_window(self, _window) -> bool:
        return True


def test_region_overlay_dpr_drag_nudge_and_confirm(qtbot):
    screen = FakeScreen(dpr=1.5, w=1920, h=1080)
    ov = RegionOverlay(screen, existing=[Region(100, 100, 200, 160, name="区域1", index=1)])
    qtbot.addWidget(ov)
    ov.show()

    with qtbot.waitSignal(ov.confirmed, timeout=2000) as sig:
        qtbot.mousePress(ov, Qt.MouseButton.LeftButton, pos=QPoint(400, 300))
        qtbot.mouseMove(ov, QPoint(520, 400))
        qtbot.mouseRelease(ov, Qt.MouseButton.LeftButton, pos=QPoint(520, 400))
        qtbot.keyClick(ov, Qt.Key.Key_Right, Qt.KeyboardModifier.ShiftModifier)
        ov.grab()  # exercise paintEvent + magnifier
        qtbot.keyClick(ov, Qt.Key.Key_Return)

    regions: list[Region] = sig.args[0]
    assert len(regions) == 2
    assert (regions[0].x, regions[0].y, regions[0].w, regions[0].h) == (100, 100, 200, 160)
    r2 = regions[1]
    assert (r2.x, r2.y) == (610, 450)  # 400*1.5 + 10, 300*1.5
    assert r2.w % 2 == 0 and r2.h % 2 == 0 and r2.w >= 128 and r2.h >= 128


def test_main_window_templates_quality_and_advanced_custom_flow(qtbot, tmp_path: Path):
    cfg_path = tmp_path / "config.json"
    win = MainWindow(
        config=AppConfig(output_dir=str(tmp_path / "out")),
        config_path=cfg_path,
        screen_provider=FakeScreenProvider(),  # type: ignore[arg-type]
        enable_live_preview=False,
    )
    qtbot.addWidget(win)
    win.show()

    rec_btn = win.findChild(QPushButton, "record_btn")
    assert rec_btn is not None and not rec_btn.isEnabled()

    # Apply quad split template -> 4 regions, record button enabled
    win.apply_split_template("quad")
    assert rec_btn.isEnabled()
    assert len(win._regions) == 4

    # Edit first region X spinbox -> updates model immediately
    sp_x = win.findChild(QSpinBox, "region_1_x")
    assert sp_x is not None
    sp_x.setValue(24)
    assert win._regions[0].x == 24

    # Switch to Quality 4 (60fps) -> estimate & hint update
    q4 = win.findChild(QPushButton, "quality_4")
    assert q4 is not None
    qtbot.mouseClick(q4, Qt.MouseButton.LeftButton)
    hint = win.findChild(QLabel, "quality_hint")
    assert hint is not None and "60fps" in hint.text()
    assert win._quality.profile().level == QualityLevel.HIGH
    assert not win._quality.profile().is_custom

    # Open Advanced panel and change rate control to VBR -> marks custom
    adv_btn = win.findChild(QPushButton, "advanced_toggle_btn")
    assert adv_btn is not None
    qtbot.mouseClick(adv_btn, Qt.MouseButton.LeftButton)
    rc_cmb = win.findChild(QComboBox, "adv_rate_control")
    assert rc_cmb is not None
    rc_cmb.setCurrentIndex(rc_cmb.findData("vbr"))
    assert win._quality.profile().is_custom is True
    assert win._quality.profile().rate_control == "vbr"

    # Reset back to preset clears custom flag
    reset_btn = win.findChild(QPushButton, "advanced_reset_btn")
    assert reset_btn is not None
    qtbot.mouseClick(reset_btn, Qt.MouseButton.LeftButton)
    assert win._quality.profile().is_custom is False
    assert win._quality.profile().rate_control == "cq"

    # Config persisted to disk
    assert cfg_path.exists()


def test_border_flash_auto_hides_after_brief_flash(qtbot):
    overlay = BorderFlashOverlay(excluder=NoOpExcluder(), duration_ms=220)  # type: ignore[arg-type]
    qtbot.addWidget(overlay)
    overlay.flash(FakeScreen(1.0, 800, 600), [Region(10, 10, 300, 200)])
    assert overlay.isVisible()
    overlay.grab()
    qtbot.waitUntil(lambda: not overlay.isVisible(), timeout=1500)


def test_mini_bar_timer_and_signals(qtbot):
    bar = MiniBar(excluder=NoOpExcluder())  # type: ignore[arg-type]
    qtbot.addWidget(bar)
    bar.set_region_count(3)
    bar.set_elapsed(3661)
    assert bar.findChild(QLabel, "mini_timer").text() == "01:01:01"  # type: ignore[union-attr]
    assert "3" in bar.findChild(QLabel, "mini_count").text()  # type: ignore[union-attr]

    with qtbot.waitSignal(bar.peek_borders_requested, timeout=1000):
        qtbot.mouseClick(bar.findChild(QPushButton, "mini_peek_btn"), Qt.MouseButton.LeftButton)
    with qtbot.waitSignal(bar.stop_requested, timeout=1000):
        qtbot.mouseClick(bar.findChild(QPushButton, "mini_stop_btn"), Qt.MouseButton.LeftButton)


def test_hotkey_shortcut_parser():
    assert parse_shortcut("F9") is not None
    assert parse_shortcut("Ctrl+Shift+A") is not None
    assert parse_shortcut("") is None


def test_multi_monitor_regions_coexist_and_window_height_stays_stable(qtbot, tmp_path: Path):
    win = MainWindow(
        config=AppConfig(output_dir=str(tmp_path / "out")),
        config_path=tmp_path / "config.json",
        screen_provider=FakeScreenProvider(dual=True),  # type: ignore[arg-type]
        enable_live_preview=False,
    )
    qtbot.addWidget(win)
    win.show()
    initial_h = win.height()

    # Add 2 regions on monitor 1
    win.apply_split_template("lr")
    assert len(win._regions) == 2

    # Switch to monitor 2 and add 2 regions -> total 4 regions across 2 monitors!
    cmb = win.findChild(QComboBox, "monitor_selector")
    assert cmb is not None
    cmb.setCurrentIndex(1)
    win.apply_split_template("tb")
    assert len(win._regions) == 4
    assert {r.monitor_id for r in win._regions} == {"fake0", "fake1"}
    hint = win.findChild(QLabel, "record_hint")
    assert hint is not None and "2 屏共 4 个区域" in hint.text()

    # Toggle system sound & mic ToggleSwitches + volume sliders + AudioLevelMeters
    sys_sw = win.findChild(ToggleSwitch, "system_sound_toggle")
    sys_meter = win.findChild(AudioLevelMeter, "system_sound_level_meter")
    sys_vol = win.findChild(QSlider, "system_sound_volume_slider")
    mic_sw = win.findChild(ToggleSwitch, "mic_audio_toggle")
    mic_vol = win.findChild(QSlider, "mic_audio_volume_slider")
    assert sys_sw is not None and sys_sw.isChecked()
    assert sys_meter is not None and sys_vol is not None
    assert mic_sw is not None and not mic_sw.isChecked() and mic_vol is not None

    sys_vol.setValue(140)
    assert win._quality.profile().system_audio_volume == 140

    qtbot.mouseClick(mic_sw, Qt.MouseButton.LeftButton)
    assert mic_sw.isChecked() and win._quality.profile().record_mic_audio is True
    mic_vol.setValue(80)
    assert win._quality.profile().mic_volume == 80

    sys_meter.set_level(0.75)
    assert sys_meter.level() == 0.75
    sys_meter.grab()
    qtbot.mouseClick(sys_sw, Qt.MouseButton.LeftButton)
    assert not sys_sw.isChecked()
    assert sys_meter.level() == 0.0
    assert win._quality.profile().record_system_audio is False

    # Open Advanced Settings and click through all 5 tabs -> window height MUST NOT stretch!
    adv_btn = win.findChild(QPushButton, "advanced_toggle_btn")
    tabs = win.findChild(QTabWidget, "advanced_tabs")
    assert adv_btn is not None and tabs is not None
    qtbot.mouseClick(adv_btn, Qt.MouseButton.LeftButton)
    for i in range(tabs.count()):
        tabs.setCurrentIndex(i)
        qtbot.wait(10)
        assert win.height() == initial_h
    qtbot.mouseClick(adv_btn, Qt.MouseButton.LeftButton)
    assert win.height() == initial_h


def test_mixed_dpi_preview_and_overlay_fill_full_canvas_not_top_left(qtbot):
    """Regression: 150% DPR 2560x1440 snapshot on 100% DPR window must fill 100% of canvas."""
    green = QColor("#00CC44")
    pm = QPixmap(2560, 1440)
    pm.fill(green)
    pm.setDevicePixelRatio(1.5)

    preview = PreviewWidget()
    qtbot.addWidget(preview)
    preview.resize(460, 184)
    preview.set_monitor_size(2560, 1440)
    preview.set_regions([Region(0, 0, 1280, 720, index=1)], None)
    preview.set_snapshot(pm)
    preview.show()

    img = preview.grab().toImage()
    canvas = preview._draw_rect()
    # Sample bottom-right quadrant (85%, 85%): would be dark #1A1A1C if shrunk by 1/1.5!
    sx = int(canvas.left() + canvas.width() * 0.85)
    sy = int(canvas.top() + canvas.height() * 0.85)
    sample = img.pixelColor(sx, sy)
    assert sample.green() > 160 and sample.red() < 40, f"Preview shrunk! Got {sample.name()}"

    # Also verify RegionOverlay with fractional 1707x960 logical <-> 2560x1440 physical (150% DPR)
    class HiDpiScreen(FakeScreen):
        def grabWindow(self, _wid: int) -> QPixmap:
            return pm

    ov = RegionOverlay(HiDpiScreen(1.5, 2560, 1440), existing=[Region(0, 0, 2560, 1440, index=1)])
    qtbot.addWidget(ov)
    ov.show()
    ov_img = ov.grab().toImage()
    ov_sample = ov_img.pixelColor(int(ov.width() * 0.85), int(ov.height() * 0.85))
    assert ov_sample.green() > 160 and ov_sample.red() < 40, (
        f"Overlay shrunk! Got {ov_sample.name()}"
    )


def test_cross_monitor_overlay_deduplicates_names_and_stop_is_idempotent(qtbot, tmp_path: Path):
    """Regression P1-1 (UI) & P1-4 (UI double-stop guard)."""
    import threading
    import time

    win = MainWindow(
        config=AppConfig(output_dir=str(tmp_path / "out")),
        config_path=tmp_path / "config.json",
        screen_provider=FakeScreenProvider(dual=True),  # type: ignore[arg-type]
        enable_live_preview=False,
    )
    qtbot.addWidget(win)
    win._on_overlay_confirmed("fake0", [Region(0, 0, 640, 360, name="区域1", index=1)])
    win._on_overlay_confirmed("fake1", [Region(0, 0, 800, 600, name="区域1", index=1)])
    assert len(win._regions) == 2
    assert len({r.name for r in win._regions}) == 2

    stop_calls = 0
    release = threading.Event()

    class _FakeEngine:
        _error_notified = False

        def stop(self) -> list[Path]:
            nonlocal stop_calls
            stop_calls += 1
            release.wait(timeout=2.0)
            return []

    win._recording = True
    win._stopping = False
    win._engine = _FakeEngine()  # type: ignore[assignment]
    win.stop_recording()
    win.stop_recording()  # second call while stopping must be ignored
    time.sleep(0.05)
    release.set()
    if win._stop_thread is not None:
        win._stop_thread.join(timeout=3.0)
    assert stop_calls == 1


def test_gui_stop_before_worker_enters_start_never_launches_ffmpeg(
    qtbot, tmp_path: Path, monkeypatch
):
    """Regression P1-2 (GUI): stop before _worker_start enters start() never launches FFmpeg."""
    import threading

    from splitrec.engine.ffmpeg_engine import FfmpegEngine
    from splitrec.ui import main_window as mw_mod

    win = MainWindow(
        config=AppConfig(output_dir=str(tmp_path / "out")),
        config_path=tmp_path / "config.json",
        screen_provider=FakeScreenProvider(),  # type: ignore[arg-type]
        enable_live_preview=False,
    )
    qtbot.addWidget(win)
    win.apply_split_template("lr")

    worker_entered = threading.Event()
    release_start = threading.Event()
    popen_called = False
    orig_start = FfmpegEngine.start

    class _DelayedStartEngine(FfmpegEngine):
        def start(self, config, max_frames=None):  # type: ignore[override]
            worker_entered.set()
            release_start.wait(timeout=5.0)
            return orig_start(self, config, max_frames=max_frames)

        def _ensure_probe(self, config):  # type: ignore[override]
            nonlocal popen_called
            popen_called = True
            return super()._ensure_probe(config)

    monkeypatch.setattr(mw_mod, "FfmpegEngine", _DelayedStartEngine)
    win._begin_engine_session()
    assert worker_entered.wait(timeout=3.0)

    # Stop BEFORE the real engine.start() body runs
    win.stop_recording()
    qtbot.waitUntil(
        lambda: not win._recording and not win._stopping and win._engine is None,
        timeout=3000,
    )

    # Now release the worker thread -> start() must see the pre-start cancel and abort!
    release_start.set()
    if win._start_thread is not None:
        win._start_thread.join(timeout=3.0)

    assert not popen_called, "FFmpeg start proceeded after pre-start stop()!"
    assert list((tmp_path / "out").rglob("*.mp4")) == []
    assert list((tmp_path / "out").rglob("*.mkv")) == []


def test_close_event_waits_for_slow_save_before_closing(qtbot, tmp_path: Path):
    """Regression P1-3: closing MainWindow during a slow finalize must wait until save finishes."""
    import threading

    win = MainWindow(
        config=AppConfig(output_dir=str(tmp_path / "out")),
        config_path=tmp_path / "config.json",
        screen_provider=FakeScreenProvider(),  # type: ignore[arg-type]
        enable_live_preview=False,
    )
    qtbot.addWidget(win)
    win.show()

    save_started = threading.Event()
    release_save = threading.Event()
    save_completed = threading.Event()

    class _SlowSaveEngine:
        _error_notified = False

        def stop(self) -> list[Path]:
            save_started.set()
            release_save.wait(timeout=5.0)
            save_completed.set()
            return []

    win._recording = True
    win._stopping = False
    win._engine = _SlowSaveEngine()  # type: ignore[assignment]

    # User clicks close while recording -> must ignore immediate close and wait for save!
    win.close()
    assert save_started.wait(timeout=3.0)
    assert win.isVisible(), "MainWindow closed before slow save completed!"
    assert win._stop_thread is not None and win._stop_thread.daemon is False
    assert not save_completed.is_set()

    # Release slow save -> MainWindow should now finish saving and auto-close!
    release_save.set()
    qtbot.waitUntil(lambda: not win.isVisible(), timeout=3000)
    assert save_completed.is_set()
    if win._stop_thread is not None:
        win._stop_thread.join(timeout=3.0)
    assert not win._stop_thread.is_alive()
