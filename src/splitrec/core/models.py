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
    monitor_id: str = ""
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
            monitor_id=self.monitor_id,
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
    phys_x: int = 0
    phys_y: int = 0


@dataclass
class RecordingProfile:
    """Quality preset plus comprehensive advanced overrides."""

    level: QualityLevel = QualityLevel.STANDARD
    is_custom: bool = False
    # Video encoding
    encoder: str = "auto"  # auto | h264_nvenc | h264_qsv | h264_amf | libx264 | ...
    codec: str = "h264"  # h264 | hevc | av1
    fps: int | None = None  # None = follow preset level
    encoder_preset: str | None = None  # fastest | fast | balanced | quality | best
    keyframe_interval_sec: int = 2
    # Rate control
    rate_control: str = "cq"  # cq | vbr | cbr
    quality_value: int | None = None  # CRF / CQ 0..51 when rate_control == "cq"
    bitrate_kbps: int | None = None  # target bitrate when vbr | cbr
    max_bitrate_kbps: int | None = None  # optional maxrate cap when vbr
    fps_mode: str = "cfr"  # cfr | vfr
    # Frame & capture
    output_scale_percent: int = 100  # 100 | 75 | 50 | custom
    pix_fmt: str = "yuv420p"  # yuv420p | yuv444p
    capture_backend: str = "ddagrab"  # ddagrab | gfxcapture | gdigrab
    draw_mouse: bool = True
    flash_border_on_start: bool = True
    countdown_seconds: int = 0
    # Audio (system loopback + microphone)
    record_system_audio: bool = True
    audio_device: str = "default"
    system_audio_volume: int = 100  # 0..200 (%)
    record_mic_audio: bool = False
    mic_device: str = "default"
    mic_volume: int = 100  # 0..200 (%)
    audio_track_mode: str = "mixed"  # mixed | separate
    audio_sample_rate: int = 48000
    audio_channels: int = 2
    audio_bitrate_kbps: int = 192
    # Output files
    container: str = "mp4"  # mp4 | mkv | mov
    filename_template: str = "{date}_{time}_{name}"
    create_session_subfolder: bool = True
    min_free_disk_gb: float = 2.0
