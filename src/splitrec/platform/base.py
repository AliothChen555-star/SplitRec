"""Cross-platform interfaces so Windows-first code stays portable to macOS and Linux."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol

from splitrec.core.models import MonitorInfo


@dataclass(frozen=True)
class CaptureInputSpec:
    """Platform-specific FFmpeg input arguments + filter graph head."""

    pre_input_args: list[str]
    filter_head: str  # e.g. "ddagrab=...,hwdownload,format=bgra" or "[0:v]"


class ScreenProvider(Protocol):
    def list_monitors(self) -> list[MonitorInfo]: ...


class CaptureSourceBuilder(Protocol):
    def build_capture(
        self, monitor: MonitorInfo, fps: int, draw_mouse: bool
    ) -> CaptureInputSpec: ...


class AudioLoopbackSource(Protocol):
    def is_available(self) -> bool: ...
    def list_devices(self) -> list[tuple[str, str]]: ...


class CaptureExcluder(Protocol):
    def exclude_window(self, window: Any) -> bool: ...


class HotkeyService(Protocol):
    def register(self, hotkey_id: int, shortcut: str, callback: Callable[[], None]) -> bool: ...
    def unregister_all(self) -> None: ...


class EncoderCandidates(Protocol):
    def preferred_encoders(self, codec: str = "h264") -> list[str]: ...
