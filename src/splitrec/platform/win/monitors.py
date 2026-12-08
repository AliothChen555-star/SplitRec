"""Windows display enumeration via Qt QScreen + Win32 physical virtual-desktop offsets."""

from __future__ import annotations

import sys

from PySide6.QtGui import QGuiApplication, QScreen

from splitrec.core.models import MonitorInfo


def _snap_even(value: float) -> int:
    return max(2, round(value / 2.0) * 2)


def _win32_monitor_rects() -> list[tuple[int, int, int, int]]:
    """Return [(phys_x, phys_y, phys_w, phys_h), ...] from Win32 EnumDisplayMonitors."""
    if sys.platform != "win32":
        return []
    try:
        import ctypes
        from ctypes import wintypes

        class RECT(ctypes.Structure):
            _fields_ = [
                ("left", wintypes.LONG),
                ("top", wintypes.LONG),
                ("right", wintypes.LONG),
                ("bottom", wintypes.LONG),
            ]

        class MONITORINFOEXW(ctypes.Structure):
            _fields_ = [
                ("cbSize", wintypes.DWORD),
                ("rcMonitor", RECT),
                ("rcWork", RECT),
                ("dwFlags", wintypes.DWORD),
                ("szDevice", wintypes.WCHAR * 32),
            ]

        user32 = ctypes.WinDLL("user32", use_last_error=True)
        rects: list[tuple[int, int, int, int]] = []
        proc_t = ctypes.WINFUNCTYPE(
            wintypes.BOOL,
            wintypes.HMONITOR,
            wintypes.HDC,
            ctypes.POINTER(RECT),
            wintypes.LPARAM,
        )

        def _cb(hmon, _hdc, _lprc, _data) -> bool:
            mi = MONITORINFOEXW()
            mi.cbSize = ctypes.sizeof(MONITORINFOEXW)
            if user32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
                r = mi.rcMonitor
                rects.append((r.left, r.top, r.right - r.left, r.bottom - r.top))
            return True

        user32.EnumDisplayMonitors(0, 0, proc_t(_cb), 0)
        return rects
    except Exception:  # noqa: BLE001
        return []


def screen_to_monitor_info(
    screen: QScreen,
    index: int,
    win32_rects: list[tuple[int, int, int, int]] | None = None,
) -> MonitorInfo:
    geo = screen.geometry()
    dpr = float(screen.devicePixelRatio() or 1.0)
    phys_w = _snap_even(geo.width() * dpr)
    phys_h = _snap_even(geo.height() * dpr)
    phys_x, phys_y = geo.x(), geo.y()

    if win32_rects:
        # Match by Win32 physical size and closest top-left (exact in Per-Monitor-v2 DPI mode).
        best = None
        for rx, ry, rw, rh in win32_rects:
            if abs(rw - phys_w) <= 2 and abs(rh - phys_h) <= 2:
                dist = abs(rx - geo.x()) + abs(ry - geo.y())
                if best is None or dist < best[0]:
                    best = (dist, rx, ry, rw, rh)
        if best is not None:
            _, phys_x, phys_y, rw, rh = best
            phys_w = _snap_even(rw)
            phys_h = _snap_even(rh)

    serial = screen.serialNumber() or screen.model() or str(index)
    mon_id = f"{screen.name()}|{serial}|{phys_w}x{phys_h}"
    label = f"显示器 {index + 1} · {phys_w}×{phys_h}"
    if abs(dpr - 1.0) > 0.01:
        label += f" ({round(dpr * 100)}%)"
    return MonitorInfo(
        id=mon_id,
        name=label,
        width=phys_w,
        height=phys_h,
        dpr=dpr,
        capture_index=index,
        phys_x=phys_x,
        phys_y=phys_y,
    )


class QtScreenProvider:
    """List available screens and resolve a MonitorInfo back to its QScreen."""

    def list_monitors(self) -> list[MonitorInfo]:
        rects = _win32_monitor_rects()
        return [
            screen_to_monitor_info(s, idx, rects)
            for idx, s in enumerate(QGuiApplication.screens())
        ]

    def find_qscreen(self, monitor_id: str) -> QScreen | None:
        screens = QGuiApplication.screens()
        rects = _win32_monitor_rects()
        for idx, s in enumerate(screens):
            if screen_to_monitor_info(s, idx, rects).id == monitor_id:
                return s
        return screens[0] if screens else None
