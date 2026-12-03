"""Windows global hotkeys via RegisterHotKey + Qt nativeEventFilter."""

from __future__ import annotations

import sys
from collections.abc import Callable

from PySide6.QtCore import QAbstractNativeEventFilter
from PySide6.QtWidgets import QApplication, QWidget

WM_HOTKEY = 0x0312
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000

_VK_MAP: dict[str, int] = {
    **{f"F{i}": 0x6F + i for i in range(1, 13)},
    **{chr(c): c for c in range(ord("A"), ord("Z") + 1)},
    **{str(d): ord(str(d)) for d in range(10)},
    "SPACE": 0x20,
    "ESC": 0x1B,
    "ENTER": 0x0D,
}


def parse_shortcut(shortcut: str) -> tuple[int, int] | None:
    """Convert e.g. 'Ctrl+Shift+A' or 'F9' into (win32_mods, vk_code)."""
    parts = [p.strip().upper() for p in shortcut.split("+") if p.strip()]
    if not parts:
        return None
    mods = MOD_NOREPEAT
    key_token = parts[-1]
    for mod in parts[:-1]:
        if mod in ("CTRL", "CONTROL"):
            mods |= MOD_CONTROL
        elif mod == "SHIFT":
            mods |= MOD_SHIFT
        elif mod == "ALT":
            mods |= MOD_ALT
        elif mod in ("WIN", "META", "SUPER"):
            mods |= MOD_WIN
    vk = _VK_MAP.get(key_token)
    if vk is None:
        return None
    return mods, vk


class _WinHotkeyFilter(QAbstractNativeEventFilter):
    def __init__(self, callbacks: dict[int, Callable[[], None]]) -> None:
        super().__init__()
        self._callbacks = callbacks

    def nativeEventFilter(self, event_type, message):  # type: ignore[override]
        if sys.platform == "win32" and bytes(event_type) == b"windows_generic_MSG":
            from ctypes import wintypes

            msg = wintypes.MSG.from_address(int(message))
            if msg.message == WM_HOTKEY:
                cb = self._callbacks.get(int(msg.wParam))
                if cb is not None:
                    cb()
                    return True, 0
        return False, 0


class WinHotkeyService:
    """Register/unregister Windows global hotkeys bound to a hidden native QWidget."""

    def __init__(self, app: QApplication) -> None:
        self._app = app
        self._callbacks: dict[int, Callable[[], None]] = {}
        self._registered_ids: set[int] = set()
        self._anchor = QWidget()
        self._anchor.winId()
        self._filter = _WinHotkeyFilter(self._callbacks)
        self._app.installNativeEventFilter(self._filter)

    def register(self, hotkey_id: int, shortcut: str, callback: Callable[[], None]) -> bool:
        if sys.platform != "win32":
            return False
        parsed = parse_shortcut(shortcut)
        if parsed is None:
            return False
        mods, vk = parsed

        import ctypes
        from ctypes import wintypes

        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
        user32.RegisterHotKey.restype = wintypes.BOOL

        hwnd = wintypes.HWND(int(self._anchor.winId()))
        ok = bool(user32.RegisterHotKey(hwnd, hotkey_id, mods, vk))
        if ok:
            self._callbacks[hotkey_id] = callback
            self._registered_ids.add(hotkey_id)
        return ok

    def unregister_all(self) -> None:
        if sys.platform != "win32":
            self._callbacks.clear()
            self._registered_ids.clear()
            return
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
        hwnd = wintypes.HWND(int(self._anchor.winId()))
        for hid in list(self._registered_ids):
            user32.UnregisterHotKey(hwnd, hid)
        self._registered_ids.clear()
        self._callbacks.clear()
