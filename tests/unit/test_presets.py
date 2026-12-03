"""Unit tests for 5-level quality presets, encoder flags, and file-size estimation."""

from __future__ import annotations

import pytest

from splitrec.core.estimate import estimate_mb_per_minute
from splitrec.core.models import QualityLevel, RecordingProfile, Region
from splitrec.core.presets import build_encoder_args, effective_fps, encoder_filter_pix_fmt


@pytest.mark.parametrize("level", list(QualityLevel))
@pytest.mark.parametrize(
    "encoder",
    [
        "h264_nvenc",
        "hevc_nvenc",
        "h264_qsv",
        "h264_amf",
        "h264_videotoolbox",
        "libx264",
        "libx265",
        "libsvtav1",
        "libopenh264",
    ],
)
def test_all_levels_and_encoders_produce_valid_flags(level: QualityLevel, encoder: str):
    profile = RecordingProfile(level=level)
    region = Region(0, 0, 960, 1080)
    args = build_encoder_args(encoder, profile, region=region)
    assert args[0:2] == ["-c:v", encoder]
    assert "-g" in args
    assert "-fps_mode" in args
    if encoder in ("hevc_nvenc", "libx265"):
        assert "-tag:v" in args and "hvc1" in args
    if encoder == "libopenh264":
        assert "-b:v" in args  # bitrate-only fallback


def test_vbr_and_cbr_overrides_replace_cq():
    vbr = RecordingProfile(rate_control="vbr", bitrate_kbps=8000, max_bitrate_kbps=14000)
    args_vbr = build_encoder_args("h264_nvenc", vbr)
    assert "-cq" not in args_vbr
    assert "-b:v" in args_vbr and "8000k" in args_vbr
    assert "-maxrate" in args_vbr and "14000k" in args_vbr

    cbr = RecordingProfile(rate_control="cbr", bitrate_kbps=5000)
    args_cbr = build_encoder_args("libx264", cbr)
    assert "-crf" not in args_cbr
    assert "-minrate" in args_cbr and "-maxrate" in args_cbr and "5000k" in args_cbr


def test_pix_fmt_respects_software_encoder_requirements():
    p = RecordingProfile(pix_fmt="yuv420p")
    assert encoder_filter_pix_fmt("h264_nvenc", p) == "nv12"
    assert encoder_filter_pix_fmt("libopenh264", p) == "yuv420p"
    assert encoder_filter_pix_fmt("libx265", p) == "yuv420p"

    p444 = RecordingProfile(pix_fmt="yuv444p")
    assert encoder_filter_pix_fmt("libx264", p444) == "yuv444p"
    assert encoder_filter_pix_fmt("libopenh264", p444) == "yuv420p"


def test_estimate_scales_monotonically_with_quality_level():
    regions = [Region(0, 0, 960, 1080), Region(960, 0, 960, 1080)]
    sizes = [
        estimate_mb_per_minute(regions, RecordingProfile(level=lvl, record_system_audio=False))
        for lvl in QualityLevel
    ]
    assert sizes == sorted(sizes)
    assert sizes[0] > 0 and sizes[-1] > sizes[0] * 5


def test_effective_fps_honors_custom_override():
    assert effective_fps(RecordingProfile(level=QualityLevel.SMALL)) == 15
    assert effective_fps(RecordingProfile(level=QualityLevel.HIGH)) == 60
    assert effective_fps(RecordingProfile(level=QualityLevel.STANDARD, fps=48)) == 48
