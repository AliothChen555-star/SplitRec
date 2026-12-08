"""Windows display enumeration via Qt QScreen with physical-pixel geometry."""

from __future__ import annotations

from PySide6.QtGui import QGuiApplication, QScreen

from splitrec.core.models import MonitorInfo


def _snap_even(value: float) -> int:
    return max(2, round(value / 2.0) * 2)


def screen_to_monitor_info(screen: QScreen, index: int) -> MonitorInfo:
    geo = screen.geometry()
    dpr = float(screen.devicePixelRatio() or 1.0)
    phys_w = _snap_even(geo.width() * dpr)
    phys_h = _snap_even(geo.height() * dpr)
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
    )


class QtScreenProvider:
    """List available screens and resolve a MonitorInfo back to its QScreen."""

    def list_monitors(self) -> list[MonitorInfo]:
        return [
            screen_to_monitor_info(s, idx)
            for idx, s in enumerate(QGuiApplication.screens())
        ]

    def find_qscreen(self, monitor_id: str) -> QScreen | None:
        screens = QGuiApplication.screens()
        for idx, s in enumerate(screens):
            if screen_to_monitor_info(s, idx).id == monitor_id:
                return s
        return screens[0] if screens else None
