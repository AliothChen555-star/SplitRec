"""Pure FFmpeg argv builder for multi-region capture and lossless remuxing."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from splitrec.core.models import RecordingProfile, Region
from splitrec.core.presets import build_encoder_args, effective_fps, encoder_filter_pix_fmt
from splitrec.platform.base import CaptureInputSpec

_ILLEGAL_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]+')


@dataclass(frozen=True)
class LiveAudioInputSpec:
    """Optional live audio input piped into the same FFmpeg recording process."""

    input_args: list[str]  # e.g. ["-thread_queue_size", "4096", "-f", "f32le", "-ar", "48000", ...]
    stream_spec: str = "0:a"


def sanitize_filename(name: str, fallback: str = "region") -> str:
    cleaned = _ILLEGAL_CHARS.sub("_", name).strip(" .")
    return cleaned or fallback


def format_output_stem(
    template: str,
    region: Region,
    now: datetime | None = None,
) -> str:
    dt = now or datetime.now()
    safe_name = sanitize_filename(region.name or f"区域{region.index}", f"region{region.index}")
    rendered = template.format(
        date=dt.strftime("%Y-%m-%d"),
        time=dt.strftime("%H-%M-%S"),
        name=safe_name,
        index=region.index,
        width=region.w,
        height=region.h,
    )
    return sanitize_filename(rendered, f"region{region.index}")


def _scale_filter(profile: RecordingProfile) -> str:
    if profile.output_scale_percent == 100:
        return ""
    pct = max(10, min(100, profile.output_scale_percent))
    # Force even output dimensions after scaling.
    return f",scale=trunc(iw*{pct}/200)*2:trunc(ih*{pct}/200)*2"


def build_recording_command(
    ffmpeg_path: str,
    capture_spec: CaptureInputSpec | dict[str, CaptureInputSpec],
    regions: list[Region],
    profile: RecordingProfile,
    encoders: list[str],
    output_paths: list[Path],
    audio_input: LiveAudioInputSpec | None = None,
    max_frames: int | None = None,
) -> list[str]:
    """Construct the exact FFmpeg argv for 1-or-more captures -> N synchronized region outputs."""
    if not regions:
        raise ValueError("At least one region is required.")
    if not (len(regions) == len(encoders) == len(output_paths)):
        raise ValueError("regions, encoders, and output_paths must have the same length.")
    for r in regions:
        if r.w < 2 or r.h < 2 or r.w % 2 != 0 or r.h % 2 != 0:
            raise ValueError(f"Region {r.name!r} has invalid/odd dimensions: {r.w}x{r.h}")

    argv: list[str] = [
        ffmpeg_path,
        "-hide_banner",
        "-nostats",
        "-progress",
        "pipe:1",
        "-y",
    ]
    next_input_idx = 0
    if audio_input is not None:
        argv += audio_input.input_args
        next_input_idx += 1

    # Group region indices by monitor while preserving order of first appearance.
    if isinstance(capture_spec, dict):
        spec_map = capture_spec
        default_key = next(iter(spec_map))
        groups: dict[str, list[int]] = {}
        for i, r in enumerate(regions):
            key = r.monitor_id if r.monitor_id in spec_map else default_key
            groups.setdefault(key, []).append(i)
    else:
        spec_map = {"__single__": capture_spec}
        groups = {"__single__": list(range(len(regions)))}

    n = len(regions)
    scale = _scale_filter(profile)
    graph_parts: list[str] = []

    for m_idx, (mon_key, indices) in enumerate(groups.items()):
        spec = spec_map[mon_key]
        head = spec.filter_head
        if spec.pre_input_args:
            argv += spec.pre_input_args
            head = head.replace("[0:v]", f"[{next_input_idx}:v]")
            next_input_idx += 1

        if len(indices) == 1:
            gi = indices[0]
            r = regions[gi]
            pix = encoder_filter_pix_fmt(encoders[gi], profile)
            graph_parts.append(f"{head},crop={r.w}:{r.h}:{r.x}:{r.y}{scale},format={pix}[v{gi}]")
        else:
            prefix = f"m{m_idx}_s" if len(groups) > 1 else "s"
            split_labels = "".join(f"[{prefix}{j}]" for j in range(len(indices)))
            graph_parts.append(f"{head},split={len(indices)}{split_labels}")
            for j, gi in enumerate(indices):
                r = regions[gi]
                pix = encoder_filter_pix_fmt(encoders[gi], profile)
                graph_parts.append(
                    f"[{prefix}{j}]crop={r.w}:{r.h}:{r.x}:{r.y}{scale},format={pix}[v{gi}]"
                )

    if audio_input is not None:
        if n == 1:
            graph_parts.append(f"[{audio_input.stream_spec}]aresample=async=1000:first_pts=0[a0]")
        else:
            a_labels = "".join(f"[a{i}]" for i in range(n))
            graph_parts.append(
                f"[{audio_input.stream_spec}]aresample=async=1000:first_pts=0,asplit={n}{a_labels}"
            )

    argv += ["-filter_complex", ";".join(graph_parts)]

    fps = effective_fps(profile)
    for i, (r, enc, out_path) in enumerate(zip(regions, encoders, output_paths, strict=True)):
        argv += ["-map", f"[v{i}]"]
        if audio_input is not None:
            argv += ["-map", f"[a{i}]"]
        if max_frames is not None:
            argv += ["-frames:v", str(max_frames)]
        argv += ["-r", str(fps)]
        argv += build_encoder_args(enc, profile, region=r)
        if audio_input is not None:
            argv += [
                "-c:a",
                "aac",
                "-ar",
                str(profile.audio_sample_rate),
                "-ac",
                str(profile.audio_channels),
                "-b:a",
                f"{profile.audio_bitrate_kbps}k",
            ]
        argv.append(str(out_path))

    return argv


def build_audio_encode_command(
    ffmpeg_path: str,
    wav_path: Path,
    m4a_path: Path,
    sample_rate: int = 48000,
    channels: int = 2,
    bitrate_kbps: int = 192,
) -> list[str]:
    """Encode captured system audio WAV once into AAC M4A for fast stream-copy into N outputs."""
    return [
        ffmpeg_path,
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-i",
        str(wav_path),
        "-c:a",
        "aac",
        "-ar",
        str(sample_rate),
        "-ac",
        str(channels),
        "-b:a",
        f"{bitrate_kbps}k",
        str(m4a_path),
    ]


def build_remux_command(
    ffmpeg_path: str,
    mkv_path: Path,
    out_path: Path,
    audio_m4a_path: Path | None = None,
    audio_offset_sec: float = 0.0,
) -> list[str]:
    """Losslessly remux crash-safe MKV into final MP4/MOV/MKV, optionally muxing pre-encoded AAC."""
    argv = [ffmpeg_path, "-hide_banner", "-loglevel", "error", "-y", "-i", str(mkv_path)]
    if audio_m4a_path is not None:
        if abs(audio_offset_sec) >= 0.005:
            argv += ["-itsoffset", f"{audio_offset_sec:.3f}"]
        argv += ["-i", str(audio_m4a_path), "-map", "0:v:0", "-map", "1:a:0", "-shortest"]
    else:
        argv += ["-map", "0"]
    argv += ["-c", "copy"]
    if out_path.suffix.lower() in (".mp4", ".mov"):
        argv += ["-movflags", "+faststart"]
    argv.append(str(out_path))
    return argv
