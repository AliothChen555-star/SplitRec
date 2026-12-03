"""Unit tests for core domain models."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from splitrec.core.models import QualityLevel, RecordingProfile, Region


def test_region_normalizes_even_dimensions_and_clamps():
    r = Region(x=-10, y=5, w=961, h=1081, index=1)
    n = r.normalized(1920, 1080)
    assert n.x == 0
    assert n.y == 5
    assert n.w == 960
    assert n.h == 1074  # 1080 - 5 = 1075 -> even 1074
    assert n.w % 2 == 0 and n.h % 2 == 0
    assert n.name == "区域1"


def test_region_clamps_near_bottom_right_edge():
    r = Region(x=1900, y=1050, w=300, h=300, index=2, name="右下角")
    n = r.normalized(1920, 1080, min_size=128)
    assert n.x == 1920 - 128
    assert n.y == 1080 - 128
    assert n.w == 128 and n.h == 128
    assert n.name == "右下角"


def test_region_rejects_invalid_screen_size():
    with pytest.raises(ValueError):
        Region(0, 0, 200, 200).normalized(0, 1080)


def test_default_profile_matches_spec():
    p = RecordingProfile()
    assert p.level == QualityLevel.STANDARD
    assert p.record_system_audio is True
    assert p.flash_border_on_start is True
    assert p.container == "mp4"
    assert p.audio_sample_rate == 48000
    assert p.keyframe_interval_sec == 2


def test_core_does_not_import_qt():
    core_dir = Path(__file__).resolve().parents[2] / "src" / "splitrec" / "core"
    for py_file in core_dir.glob("*.py"):
        tree = ast.parse(py_file.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert not alias.name.startswith("PySide6"), f"{py_file} imports {alias.name}"
            elif isinstance(node, ast.ImportFrom) and node.module:
                assert not node.module.startswith("PySide6"), f"{py_file} imports {node.module}"
