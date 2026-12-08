"""Approximate file-size estimation for UI display (pure Python)."""

from __future__ import annotations

from splitrec.core.models import RecordingProfile, Region
from splitrec.core.presets import effective_fps, get_preset


def estimate_mb_per_minute(regions: list[Region], profile: RecordingProfile) -> float:
    """Return estimated combined output size in MB/min across all enabled regions."""
    enabled = [r for r in regions if r.enabled]
    if not enabled:
        return 0.0

    preset = get_preset(profile.level)
    fps = effective_fps(profile)
    scale = max(0.1, profile.output_scale_percent / 100.0)

    if profile.rate_control == "cq":
        total_px = sum(r.w * r.h for r in enabled)
        cq_factor = 1.0
        if profile.quality_value is not None:
            cq_factor = 2.0 ** ((preset.x264_crf - profile.quality_value) / 6.0)
        video_mb = total_px * (scale * scale) * fps * preset.bpp * cq_factor * 60.0 / 8.0 / 1e6
    else:
        br_kbps = profile.bitrate_kbps or 6000
        video_mb = br_kbps * len(enabled) * 60.0 / 8.0 / 1000.0

    codec_factor = {"h264": 1.0, "hevc": 0.72, "av1": 0.58}.get(profile.codec, 1.0)
    video_mb *= codec_factor

    audio_tracks = 0
    if profile.record_system_audio and profile.record_mic_audio:
        audio_tracks = 2 if profile.audio_track_mode == "separate" else 1
    elif profile.record_system_audio or profile.record_mic_audio:
        audio_tracks = 1
    audio_mb = audio_tracks * profile.audio_bitrate_kbps * len(enabled) * 60.0 / 8.0 / 1000.0

    return round(video_mb + audio_mb, 1)
