"""Abstract interface for recording backends."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Protocol

from splitrec.core.models import MonitorInfo, RecordingProfile, Region


class EngineState(Enum):
    IDLE = "idle"
    PREPARING = "preparing"
    RECORDING = "recording"
    STOPPING = "stopping"
    FINALIZING = "finalizing"
    ERROR = "error"


@dataclass(frozen=True)
class RecordingProgress:
    frame: int
    fps: float
    elapsed_seconds: float
    dropped_frames: int = 0


@dataclass(frozen=True)
class SessionConfig:
    monitor: MonitorInfo
    regions: list[Region]
    profile: RecordingProfile
    output_dir: Path
    monitors: dict[str, MonitorInfo] | None = None

    def resolved_monitors(self) -> dict[str, MonitorInfo]:
        if self.monitors:
            return dict(self.monitors)
        return {self.monitor.id: self.monitor}


class RecorderEngine(Protocol):
    @property
    def state(self) -> EngineState: ...

    def start(self, config: SessionConfig) -> None: ...

    def stop(self) -> list[Path]: ...
