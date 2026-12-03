"""Quality presets (levels 1-5) and encoder flag mapping (pure Python)."""

from __future__ import annotations

from dataclasses import dataclass

from splitrec.core.models import QualityLevel, RecordingProfile, Region


@dataclass(frozen=True)
class QualityPreset:
    level: QualityLevel
    name: str
    description: str
    fps: int
    bpp: float
    speed_tier: str  # fastest | fast | balanced | quality | best
    x264_crf: int
    nvenc_cq: int
    qsv_icq: int
    amf_qp: int
    vt_q: int  # Apple VideoToolbox (higher = better)


PRESETS: dict[QualityLevel, QualityPreset] = {
    QualityLevel.SMALL: QualityPreset(
        level=QualityLevel.SMALL,
        name="省空间",
        description="长时间挂机、文档/PPT 演示",
        fps=15,
        bpp=0.02,
        speed_tier="fast",
        x264_crf=30,
        nvenc_cq=32,
        qsv_icq=32,
        amf_qp=32,
        vt_q=40,
    ),
    QualityLevel.SMOOTH: QualityPreset(
        level=QualityLevel.SMOOTH,
        name="流畅",
        description="网课、会议、日常教程",
        fps=30,
        bpp=0.035,
        speed_tier="fast",
        x264_crf=26,
        nvenc_cq=28,
        qsv_icq=28,
        amf_qp=28,
        vt_q=50,
    ),
    QualityLevel.STANDARD: QualityPreset(
        level=QualityLevel.STANDARD,
        name="标准",
        description="通用，默认",
        fps=30,
        bpp=0.055,
        speed_tier="balanced",
        x264_crf=23,
        nvenc_cq=24,
        qsv_icq=24,
        amf_qp=24,
        vt_q=60,
    ),
    QualityLevel.HIGH: QualityPreset(
        level=QualityLevel.HIGH,
        name="高清",
        description="游戏、动画、快速滚动内容",
        fps=60,
        bpp=0.08,
        speed_tier="quality",
        x264_crf=20,
        nvenc_cq=21,
        qsv_icq=21,
        amf_qp=21,
        vt_q=70,
    ),
    QualityLevel.MAX: QualityPreset(
        level=QualityLevel.MAX,
        name="极致",
        description="后期剪辑素材",
        fps=60,
        bpp=0.12,
        speed_tier="best",
        x264_crf=16,
        nvenc_cq=17,
        qsv_icq=17,
        amf_qp=17,
        vt_q=80,
    ),
}

_X264_PRESET = {
    "fastest": "ultrafast",
    "fast": "veryfast",
    "balanced": "faster",
    "quality": "fast",
    "best": "medium",
}
_NVENC_PRESET = {
    "fastest": "p2",
    "fast": "p3",
    "balanced": "p5",
    "quality": "p6",
    "best": "p7",
}
_QSV_PRESET = {
    "fastest": "veryfast",
    "fast": "faster",
    "balanced": "medium",
    "quality": "slow",
    "best": "veryslow",
}
_SVTAV1_PRESET = {
    "fastest": "10",
    "fast": "9",
    "balanced": "8",
    "quality": "7",
    "best": "6",
}

# Encoders that expect yuv420p (or yuv444p) rather than nv12 in filter graphs.
_SW_YUV_ENCODERS = frozenset({"libopenh264", "libx265", "libsvtav1", "libaom-av1"})


def get_preset(level: QualityLevel) -> QualityPreset:
    return PRESETS[QualityLevel(level)]


def effective_fps(profile: RecordingProfile) -> int:
    return profile.fps if profile.fps is not None else get_preset(profile.level).fps


def effective_speed_tier(profile: RecordingProfile) -> str:
    return (
        profile.encoder_preset
        if profile.encoder_preset is not None
        else get_preset(profile.level).speed_tier
    )


def encoder_filter_pix_fmt(encoder: str, profile: RecordingProfile) -> str:
    """Pixel format to place at the tail of each crop branch before encoding."""
    if profile.pix_fmt == "yuv444p" and encoder in (
        "libx264", "libx265", "h264_nvenc", "hevc_nvenc"
    ):
        return "yuv444p"
    if encoder in _SW_YUV_ENCODERS:
        return "yuv420p"
    return "nv12"


def estimate_region_bitrate_kbps(region: Region, profile: RecordingProfile) -> int:
    """Fallback target bitrate (kbps) for encoders without constant-quality mode (e.g. OpenH264)."""
    if profile.bitrate_kbps:
        return max(300, profile.bitrate_kbps)
    preset = get_preset(profile.level)
    fps = effective_fps(profile)
    scale = max(0.1, profile.output_scale_percent / 100.0)
    bps = region.w * region.h * (scale * scale) * fps * preset.bpp
    return max(500, round(bps / 1000))


def build_encoder_args(
    encoder: str,
    profile: RecordingProfile,
    region: Region | None = None,
) -> list[str]:
    """Return FFmpeg output video encoder arguments for one stream."""
    preset = get_preset(profile.level)
    fps = effective_fps(profile)
    tier = effective_speed_tier(profile)
    gop = max(1, fps * max(1, profile.keyframe_interval_sec))
    rc = profile.rate_control

    args: list[str] = ["-c:v", encoder]

    if encoder.endswith("_nvenc"):
        args += ["-preset", _NVENC_PRESET.get(tier, "p5")]
        if rc == "cq":
            cq = profile.quality_value if profile.quality_value is not None else preset.nvenc_cq
            args += ["-rc", "vbr", "-cq", str(cq), "-b:v", "0"]
        elif rc == "vbr":
            br = profile.bitrate_kbps or 6000
            args += ["-rc", "vbr", "-b:v", f"{br}k"]
            if profile.max_bitrate_kbps:
                args += [
                    "-maxrate",
                    f"{profile.max_bitrate_kbps}k",
                    "-bufsize",
                    f"{profile.max_bitrate_kbps * 2}k",
                ]
        else:  # cbr
            br = profile.bitrate_kbps or 6000
            args += ["-rc", "cbr", "-b:v", f"{br}k", "-maxrate", f"{br}k", "-bufsize", f"{br}k"]

    elif encoder.endswith("_qsv"):
        args += ["-preset", _QSV_PRESET.get(tier, "medium")]
        if rc == "cq":
            icq = profile.quality_value if profile.quality_value is not None else preset.qsv_icq
            args += ["-global_quality", str(icq)]
        else:
            br = profile.bitrate_kbps or 6000
            args += ["-b:v", f"{br}k"]
            if rc == "cbr":
                args += ["-maxrate", f"{br}k", "-bufsize", f"{br}k"]
            elif profile.max_bitrate_kbps:
                args += ["-maxrate", f"{profile.max_bitrate_kbps}k"]

    elif encoder.endswith("_amf"):
        if rc == "cq":
            qp = profile.quality_value if profile.quality_value is not None else preset.amf_qp
            args += ["-rc", "cqp", "-qp_i", str(qp), "-qp_p", str(qp)]
        else:
            br = profile.bitrate_kbps or 6000
            args += ["-rc", "cbr" if rc == "cbr" else "vbr_peak", "-b:v", f"{br}k"]
            if profile.max_bitrate_kbps and rc == "vbr":
                args += ["-maxrate", f"{profile.max_bitrate_kbps}k"]

    elif encoder.endswith("_videotoolbox"):
        if rc == "cq":
            q = profile.quality_value if profile.quality_value is not None else preset.vt_q
            args += ["-q:v", str(q)]
        else:
            br = profile.bitrate_kbps or 6000
            args += ["-b:v", f"{br}k"]

    elif encoder in ("libx264", "libx265"):
        args += ["-preset", _X264_PRESET.get(tier, "faster")]
        if rc == "cq":
            crf = profile.quality_value if profile.quality_value is not None else preset.x264_crf
            args += ["-crf", str(crf)]
        else:
            br = profile.bitrate_kbps or 6000
            args += ["-b:v", f"{br}k"]
            if rc == "cbr":
                args += ["-minrate", f"{br}k", "-maxrate", f"{br}k", "-bufsize", f"{br}k"]
            elif profile.max_bitrate_kbps:
                args += [
                    "-maxrate",
                    f"{profile.max_bitrate_kbps}k",
                    "-bufsize",
                    f"{profile.max_bitrate_kbps * 2}k",
                ]

    elif encoder == "libsvtav1":
        args += ["-preset", _SVTAV1_PRESET.get(tier, "8")]
        if rc == "cq":
            crf = (
                profile.quality_value
                if profile.quality_value is not None
                else preset.x264_crf + 6
            )
            args += ["-crf", str(min(63, crf))]
        else:
            br = profile.bitrate_kbps or 4000
            args += ["-b:v", f"{br}k"]

    else:
        # libopenh264, h264_mf, or any bitrate-only fallback
        br = (
            estimate_region_bitrate_kbps(region, profile)
            if region is not None
            else (profile.bitrate_kbps or 6000)
        )
        args += ["-b:v", f"{br}k"]

    if encoder in ("hevc_nvenc", "hevc_qsv", "hevc_amf", "hevc_videotoolbox", "libx265"):
        args += ["-tag:v", "hvc1"]

    args += ["-g", str(gop), "-fps_mode", profile.fps_mode]
    return args
