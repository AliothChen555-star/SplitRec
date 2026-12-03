"""Exclude SplitRec's own top-level windows from Windows screen capture."""

from __future__ import annotations

import sys
from typing import Any

WDA_NONE = 0x0
WDA_MONITOR = 0x1
WDA_EXCLUDEFROMCAPTURE = 0x11


class WinCaptureExcluder:
    """Apply WDA_EXCLUDEFROMCAPTURE (Win10 2004+) with WDA_MONITOR fallback."""

    def exclude_window(self, window: Any) -> bool:
        if sys.platform != "win32":
            return False
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.SetWindowDisplayAffinity.argtypes = [wintypes.HWND, wintypes.DWORD]
        user32.SetWindowDisplayAffinity.restype = wintypes.BOOL

        hwnd = wintypes.HWND(int(window.winId()))
        if user32.SetWindowDisplayAffinity(hwnd, WDA_EXCLUDEFROMCAPTURE):
            return True
        return bool(user32.SetWindowDisplayAffinity(hwnd, WDA_MONITOR))
