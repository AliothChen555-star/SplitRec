"""Core domain models for SplitRec (pure Python, physical pixels only)."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import IntEnum
from uuid import uuid4

MIN_REGION_SIZE = 128


class QualityLevel(IntEnum):
    SMALL = 1
    SMOOTH = 2
    STANDARD = 3
    HIGH = 4
    MAX = 5


@dataclass
class Region:
    """A rectangular capture region in physical pixels relative to one monitor's top-left."""

    x: int
    y: int
    w: int
    h: int
    name: str = ""
    index: int = 1
    enabled: bool = True
    id: str = field(default_factory=lambda: uuid4().hex[:8])

    def normalized(
        self,
        screen_w: int,
        screen_h: int,
        min_size: int = MIN_REGION_SIZE,
    ) -> Region:
        """Return a copy clamped inside the screen with even width and height."""
        if screen_w < 2 or screen_h < 2:
            raise ValueError(f"Invalid screen size: {screen_w}x{screen_h}")
        eff_min_w = min(min_size, screen_w) & ~1
        eff_min_h = min(min_size, screen_h) & ~1
        x = max(0, min(self.x, screen_w - eff_min_w))
        y = max(0, min(self.y, screen_h - eff_min_h))
        w = max(eff_min_w, min(self.w, screen_w - x) & ~1)
        h = max(eff_min_h, min(self.h, screen_h - y) & ~1)
        return Region(
            id=self.id,
            index=self.index,
            name=self.name or f"区域{self.index}",
            x=x,
            y=y,
            w=w,
            h=h,
            enabled=self.enabled,
        )


@dataclass(frozen=True)
class MonitorInfo:
    """Physical geometry of one display."""

    id: str
    name: str
    width: int
    height: int
    dpr: float = 1.0
    capture_index: int = 0


@dataclass
class RecordingProfile:
    """Quality preset plus optional advanced overrides."""

    level: QualityLevel = QualityLevel.STANDARD
    fps: int | None = None
    encoder: str = "auto"
    codec: str = "h264"
    rate_control: str = "cq"  # cq | vbr | cbr
    quality_value: int | None = None
    bitrate_kbps: int | None = None
    draw_mouse: bool = True
    record_system_audio: bool = True
    audio_bitrate_kbps: int = 192
    container: str = "mp4"
