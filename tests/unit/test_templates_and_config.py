"""Unit tests for split-screen templates and config persistence (pure Python)."""

from __future__ import annotations

from pathlib import Path

import pytest

from splitrec.core.config import AppConfig, load_config, save_config
from splitrec.core.models import QualityLevel, RecordingProfile, Region
from splitrec.core.templates import apply_template


@pytest.mark.parametrize(
    ("tid", "expected_count"),
    [
        ("lr", 2),
        ("tb", 2),
        ("quad", 4),
        ("tri", 3),
        ("portrait_9_16", 1),
        ("full", 1),
        ("clear", 0),
    ],
)
def test_templates_return_valid_even_regions(tid: str, expected_count: int):
    regions = apply_template(tid, 2560, 1440)
    assert len(regions) == expected_count
    for r in regions:
        assert r.w % 2 == 0 and r.h % 2 == 0
        assert r.x >= 0 and r.x + r.w <= 2560
        assert r.y >= 0 and r.y + r.h <= 1440


def test_config_save_and_load_roundtrip(tmp_path: Path):
    cfg_path = tmp_path / "config.json"
    cfg = AppConfig(
        output_dir=str(tmp_path / "out"),
        selected_monitor_id="DISPLAY1|1920x1080",
        profile=RecordingProfile(
            level=QualityLevel.HIGH,
            is_custom=True,
            encoder="nvenc",
            rate_control="vbr",
            bitrate_kbps=9000,
            max_bitrate_kbps=15000,
            flash_border_on_start=True,
            audio_bitrate_kbps=256,
        ),
    )
    cfg.set_regions(
        "DISPLAY1|1920x1080",
        [Region(0, 0, 960, 1080, name="左屏", index=1)],
    )
    save_config(cfg, cfg_path)

    loaded = load_config(cfg_path)
    assert loaded.output_dir == str(tmp_path / "out")
    assert loaded.profile.level == QualityLevel.HIGH
    assert loaded.profile.is_custom is True
    assert loaded.profile.bitrate_kbps == 9000
    assert loaded.profile.max_bitrate_kbps == 15000
    assert loaded.profile.flash_border_on_start is True
    regions = loaded.get_regions("DISPLAY1|1920x1080")
    assert len(regions) == 1
    assert (regions[0].x, regions[0].y, regions[0].w, regions[0].h) == (0, 0, 960, 1080)
