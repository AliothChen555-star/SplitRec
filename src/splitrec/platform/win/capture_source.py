"""Windows FFmpeg capture source builder (ddagrab / gfxcapture / gdigrab)."""

from __future__ import annotations

from splitrec.core.models import MonitorInfo
from splitrec.platform.base import CaptureInputSpec


class WinCaptureSourceBuilder:
    """Build Windows screen capture input arguments for FFmpeg."""

    def __init__(self, backend: str = "ddagrab") -> None:
        self.backend = backend

    def build_capture(self, monitor: MonitorInfo, fps: int, draw_mouse: bool) -> CaptureInputSpec:
        mouse = 1 if draw_mouse else 0
        if self.backend == "ddagrab":
            return CaptureInputSpec(
                pre_input_args=[],
                filter_head=(
                    f"ddagrab=output_idx={monitor.capture_index}"
                    f":framerate={fps}:draw_mouse={mouse},hwdownload,format=bgra"
                ),
            )
        if self.backend == "gfxcapture":
            return CaptureInputSpec(
                pre_input_args=[],
                filter_head=(
                    f"gfxcapture=monitor_idx={monitor.capture_index}"
                    f":max_framerate={fps}:capture_cursor={mouse},hwdownload,format=bgra"
                ),
            )
        if self.backend == "gdigrab":
            return CaptureInputSpec(
                pre_input_args=[
                    "-f",
                    "gdigrab",
                    "-framerate",
                    str(fps),
                    "-draw_mouse",
                    str(mouse),
                    "-offset_x",
                    str(monitor.phys_x),
                    "-offset_y",
                    str(monitor.phys_y),
                    "-video_size",
                    f"{monitor.width}x{monitor.height}",
                    "-i",
                    "desktop",
                ],
                filter_head="[0:v]format=bgra",
            )
        raise ValueError(f"Unsupported Windows capture backend: {self.backend!r}")


class SyntheticCaptureSourceBuilder:
    """Synthetic testsrc2 source for headless CI and automated engine integration tests."""

    def __init__(self, duration_sec: float | None = None) -> None:
        self.duration_sec = duration_sec

    def build_capture(self, monitor: MonitorInfo, fps: int, draw_mouse: bool) -> CaptureInputSpec:
        pre: list[str] = ["-f", "lavfi"]
        if self.duration_sec is not None:
            pre += ["-t", f"{self.duration_sec:.3f}"]
        pre += ["-i", f"testsrc2=size={monitor.width}x{monitor.height}:rate={fps}"]
        return CaptureInputSpec(pre_input_args=pre, filter_head="[0:v]format=bgra")
