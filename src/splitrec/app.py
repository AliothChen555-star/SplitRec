"""GUI application bootstrap: Per-Monitor DPI, single instance, dark theme, global hotkeys."""

from __future__ import annotations

import sys

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication

from splitrec.core.config import load_config
from splitrec.platform.win.hotkeys import WinHotkeyService
from splitrec.ui.main_window import MainWindow
from splitrec.ui.theme import apply_theme

SINGLE_INSTANCE_KEY = "SplitRecSingleInstance"
HOTKEY_RECORD_ID = 1
HOTKEY_SELECT_ID = 2


def _ensure_single_instance(on_activate) -> QLocalServer | None:
    sock = QLocalSocket()
    sock.connectToServer(SINGLE_INSTANCE_KEY)
    if sock.waitForConnected(200):
        sock.write(b"activate")
        sock.waitForBytesWritten(200)
        return None
    QLocalServer.removeServer(SINGLE_INSTANCE_KEY)
    server = QLocalServer()
    server.listen(SINGLE_INSTANCE_KEY)
    server.newConnection.connect(lambda: (server.nextPendingConnection(), on_activate()))
    return server


def run_gui(argv: list[str] | None = None) -> int:
    QGuiApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    app = QApplication(sys.argv if argv is None else ["splitrec", *argv])
    app.setApplicationName("SplitRec")
    apply_theme(app)

    cfg = load_config()
    window = MainWindow(config=cfg)

    server = _ensure_single_instance(window._activate_window)
    if server is None:
        return 0

    hotkeys = WinHotkeyService(app)
    hotkeys.register(HOTKEY_RECORD_ID, cfg.hotkey_record, window.toggle_recording)
    hotkeys.register(HOTKEY_SELECT_ID, cfg.hotkey_select, window.open_region_overlay)
    app.aboutToQuit.connect(hotkeys.unregister_all)

    window.show()
    return int(app.exec())
