"""Configuration and layout persistence (pure Python + platformdirs)."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from splitrec.core.models import QualityLevel, RecordingProfile, Region


def default_config_path() -> Path:
    try:
        from platformdirs import user_config_dir

        base = Path(user_config_dir("SplitRec", appauthor=False))
    except ImportError:
        base = Path.home() / ".config" / "SplitRec"
    return base / "config.json"


def default_output_dir() -> Path:
    videos = Path.home() / "Videos"
    if videos.exists():
        return videos / "SplitRec"
    return Path.home() / "SplitRec"


@dataclass
class AppConfig:
    output_dir: str = field(default_factory=lambda: str(default_output_dir()))
    selected_monitor_id: str = ""
    regions_by_monitor: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    saved_layouts: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    profile: RecordingProfile = field(default_factory=RecordingProfile)
    custom_presets: dict[str, dict[str, Any]] = field(default_factory=dict)
    hotkey_record: str = "F9"
    hotkey_select: str = "Ctrl+Shift+A"
    ffmpeg_path: str = ""
    window_geometry: list[int] | None = None  # [x, y, w, h]

    def get_regions(self, monitor_id: str) -> list[Region]:
        items = self.regions_by_monitor.get(monitor_id, [])
        result: list[Region] = []
        for i, d in enumerate(items):
            result.append(
                Region(
                    id=str(d.get("id", f"r{i + 1}")),
                    index=i + 1,
                    name=str(d.get("name", f"区域{i + 1}")),
                    x=int(d["x"]),
                    y=int(d["y"]),
                    w=int(d["w"]),
                    h=int(d["h"]),
                    enabled=bool(d.get("enabled", True)),
                    monitor_id=str(d.get("monitor_id") or monitor_id),
                )
            )
        return result

    def get_all_regions(self, monitor_ids: list[str]) -> list[Region]:
        """Load regions across all active monitors with continuous 1..N numbering."""
        combined: list[Region] = []
        for mid in monitor_ids:
            for r in self.get_regions(mid):
                r.index = len(combined) + 1
                combined.append(r)
        return combined

    def set_all_regions(self, monitor_ids: list[str], regions: list[Region]) -> None:
        """Persist regions grouped by monitor_id."""
        grouped: dict[str, list[Region]] = {mid: [] for mid in monitor_ids}
        for r in regions:
            mid = r.monitor_id or (monitor_ids[0] if monitor_ids else "")
            grouped.setdefault(mid, []).append(r)
        for mid, items in grouped.items():
            self.set_regions(mid, items)

    def set_regions(self, monitor_id: str, regions: list[Region]) -> None:
        self.regions_by_monitor[monitor_id] = [
            {
                "id": r.id,
                "index": i + 1,
                "name": r.name or f"区域{i + 1}",
                "x": r.x,
                "y": r.y,
                "w": r.w,
                "h": r.h,
                "enabled": r.enabled,
                "monitor_id": r.monitor_id or monitor_id,
            }
            for i, r in enumerate(regions)
        ]

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["profile"]["level"] = int(self.profile.level)
        return d

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> AppConfig:
        prof_raw = dict(data.get("profile", {}))
        if "level" in prof_raw:
            prof_raw["level"] = QualityLevel(int(prof_raw["level"]))
        valid_fields = RecordingProfile.__dataclass_fields__
        prof_filtered = {k: v for k, v in prof_raw.items() if k in valid_fields}
        profile = RecordingProfile(**prof_filtered)
        return cls(
            output_dir=str(data.get("output_dir") or default_output_dir()),
            selected_monitor_id=str(data.get("selected_monitor_id", "")),
            regions_by_monitor=dict(data.get("regions_by_monitor", {})),
            saved_layouts=dict(data.get("saved_layouts", {})),
            profile=profile,
            custom_presets=dict(data.get("custom_presets", {})),
            hotkey_record=str(data.get("hotkey_record", "F9")),
            hotkey_select=str(data.get("hotkey_select", "Ctrl+Shift+A")),
            ffmpeg_path=str(data.get("ffmpeg_path", "")),
            window_geometry=data.get("window_geometry"),
        )


def load_config(path: Path | None = None) -> AppConfig:
    cfg_path = path or default_config_path()
    if not cfg_path.exists():
        return AppConfig()
    try:
        data = json.loads(cfg_path.read_text(encoding="utf-8-sig"))
        return AppConfig.from_dict(data)
    except (OSError, ValueError, TypeError):
        return AppConfig()


def save_config(cfg: AppConfig, path: Path | None = None) -> Path:
    cfg_path = path or default_config_path()
    cfg_path.parent.mkdir(parents=True, exist_ok=True)
    cfg_path.write_text(
        json.dumps(cfg.to_dict(), indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    return cfg_path
