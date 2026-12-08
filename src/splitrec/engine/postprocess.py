"""Post-processing: encode/mix captured WAV audio tracks once, remux MKVs to final container."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import uuid
from pathlib import Path

from splitrec.core.ffmpeg_cmd import (
    AudioTrackSpec,
    MuxAudioInput,
    build_audio_encode_command,
    build_audio_mix_command,
    build_remux_command,
)

CREATE_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0


def _find_ffprobe(ffmpeg_path: str) -> str | None:
    ff = Path(ffmpeg_path)
    sibling = ff.with_name("ffprobe.exe" if ff.suffix.lower() == ".exe" else "ffprobe")
    if sibling.exists():
        return str(sibling)
    return shutil.which("ffprobe")


def _probe_video_duration(ffmpeg_path: str, video_path: Path) -> float | None:
    """Return authoritative video duration in seconds from ffprobe, or None if unavailable."""
    ffprobe = _find_ffprobe(ffmpeg_path)
    if not ffprobe:
        return None
    try:
        p = subprocess.run(
            [
                ffprobe,
                "-v",
                "error",
                "-select_streams",
                "v:0",
                "-show_entries",
                "format=duration:stream=duration,nb_frames,r_frame_rate",
                "-of",
                "json",
                str(video_path),
            ],
            capture_output=True,
            timeout=15.0,
            creationflags=CREATE_NO_WINDOW,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if p.returncode != 0:
        return None
    try:
        data = json.loads(p.stdout.decode("utf-8", "replace"))
    except ValueError:
        return None

    for stream in data.get("streams", []):
        raw_dur = stream.get("duration")
        if raw_dur not in (None, "N/A", ""):
            try:
                val = float(raw_dur)
                if val > 0:
                    return val
            except ValueError:
                pass
    fmt_dur = data.get("format", {}).get("duration")
    if fmt_dur not in (None, "N/A", ""):
        try:
            val = float(fmt_dur)
            if val > 0:
                return val
        except ValueError:
            pass
    return None


def _align_track_timing(
    offset_sec: float, video_duration: float | None
) -> tuple[float, float | None, float]:
    """Compute (trim_start_sec, target_duration_sec, mux_offset_sec) aligned to video duration."""
    if video_duration is None or video_duration <= 0:
        return (0.0, None, offset_sec)
    if offset_sec < -0.005:
        return (-offset_sec, video_duration, 0.0)
    if offset_sec >= 0.005:
        remaining = max(0.05, video_duration - offset_sec)
        return (0.0, remaining, offset_sec)
    return (0.0, video_duration, 0.0)


def _run_checked(argv: list[str], timeout: float = 300.0) -> None:
    p = subprocess.run(
        argv,
        capture_output=True,
        timeout=timeout,
        creationflags=CREATE_NO_WINDOW,
    )
    if p.returncode != 0:
        err = p.stderr.decode("utf-8", "replace").strip()
        raise RuntimeError(f"FFmpeg post-process failed (exit={p.returncode}): {err[:300]}")


def finalize_session(
    ffmpeg_path: str,
    mkv_paths: list[Path],
    target_container: str = "mp4",
    audio_wav_path: Path | None = None,
    audio_offset_sec: float = 0.0,
    audio_sample_rate: int = 48000,
    audio_channels: int = 2,
    audio_bitrate_kbps: int = 192,
    audio_tracks: list[AudioTrackSpec] | None = None,
    audio_track_mode: str = "mixed",
    keep_temp: bool = False,
    final_paths: list[Path] | None = None,
) -> list[Path]:
    """Remux crash-safe MKV files into final deliverables and optionally mux 1+ audio tracks.

    Supports:
    - 0 tracks: lossless video remux
    - 1 track: volume-adjusted AAC encode once -> stream-copy into each region file
    - 2+ tracks + 'mixed': mix with per-track volume & relative offset into 1 AAC track
    - 2+ tracks + 'separate': encode each track independently and mux all tracks with titles
    """
    ext = "." + target_container.lower().lstrip(".")
    if final_paths is not None and len(final_paths) != len(mkv_paths):
        raise ValueError("final_paths must have the same length as mkv_paths.")

    valid_pairs: list[tuple[Path, Path]] = []
    for i, mkv in enumerate(mkv_paths):
        if mkv.exists() and mkv.stat().st_size > 0:
            target = final_paths[i] if final_paths is not None else mkv.with_suffix(ext)
            valid_pairs.append((mkv, target))
    if not valid_pairs:
        return []

    raw_tracks: list[AudioTrackSpec] = list(audio_tracks or [])
    if not raw_tracks and audio_wav_path is not None:
        raw_tracks = [
            AudioTrackSpec(
                wav_path=audio_wav_path,
                title="System Audio",
                volume_percent=100,
                offset_sec=audio_offset_sec,
            )
        ]

    valid_tracks = [
        t for t in raw_tracks if t.wav_path.exists() and t.wav_path.stat().st_size > 44
    ]

    video_dur = _probe_video_duration(ffmpeg_path, valid_pairs[0][0]) if valid_tracks else None
    run_tag = uuid.uuid4().hex[:8]
    mux_inputs: list[MuxAudioInput] = []
    temp_m4as: list[Path] = []

    if len(valid_tracks) == 1:
        t = valid_tracks[0]
        m4a = t.wav_path.with_name(f"._splitrec_a_{run_tag}_0.m4a")
        trim_s, target_dur, mux_off = _align_track_timing(t.offset_sec, video_dur)
        _run_checked(
            build_audio_encode_command(
                ffmpeg_path=ffmpeg_path,
                wav_path=t.wav_path,
                m4a_path=m4a,
                sample_rate=audio_sample_rate,
                channels=audio_channels,
                bitrate_kbps=audio_bitrate_kbps,
                volume_percent=t.volume_percent,
                trim_start_sec=trim_s,
                target_duration_sec=target_dur,
            )
        )
        temp_m4as.append(m4a)
        mux_inputs.append(MuxAudioInput(path=m4a, title=t.title, offset_sec=mux_off))
    elif len(valid_tracks) > 1 and audio_track_mode == "mixed":
        m4a = valid_tracks[0].wav_path.with_name(f"._splitrec_mix_{run_tag}.m4a")
        base_offset = min(t.offset_sec for t in valid_tracks)
        trim_s, target_dur, mux_off = _align_track_timing(base_offset, video_dur)
        _run_checked(
            build_audio_mix_command(
                ffmpeg_path=ffmpeg_path,
                tracks=valid_tracks,
                m4a_path=m4a,
                sample_rate=audio_sample_rate,
                channels=audio_channels,
                bitrate_kbps=audio_bitrate_kbps,
                trim_start_sec=trim_s,
                target_duration_sec=target_dur,
            )
        )
        temp_m4as.append(m4a)
        mux_inputs.append(MuxAudioInput(path=m4a, title="Mixed Audio", offset_sec=mux_off))
    elif len(valid_tracks) > 1:
        for idx, t in enumerate(valid_tracks):
            m4a = t.wav_path.with_name(f"._splitrec_a_{run_tag}_{idx}.m4a")
            trim_s, target_dur, mux_off = _align_track_timing(t.offset_sec, video_dur)
            _run_checked(
                build_audio_encode_command(
                    ffmpeg_path=ffmpeg_path,
                    wav_path=t.wav_path,
                    m4a_path=m4a,
                    sample_rate=audio_sample_rate,
                    channels=audio_channels,
                    bitrate_kbps=audio_bitrate_kbps,
                    volume_percent=t.volume_percent,
                    trim_start_sec=trim_s,
                    target_duration_sec=target_dur,
                )
            )
            temp_m4as.append(m4a)
            mux_inputs.append(MuxAudioInput(path=m4a, title=t.title, offset_sec=mux_off))

    produced: list[Path] = []
    for idx, (mkv, target) in enumerate(valid_pairs):
        if ext == ".mkv" and not mux_inputs:
            if mkv != target:
                if keep_temp:
                    shutil.copy2(mkv, target)
                else:
                    mkv.replace(target)
            produced.append(target)
            continue

        tmp_out = target.with_name(f"._splitrec_remux_{run_tag}_{idx}{ext}")
        try:
            _run_checked(
                build_remux_command(
                    ffmpeg_path=ffmpeg_path,
                    mkv_path=mkv,
                    out_path=tmp_out,
                    audio_tracks=mux_inputs,
                )
            )
            if not tmp_out.exists() or tmp_out.stat().st_size == 0:
                raise RuntimeError(f"Remux produced empty output: {target}")

            if keep_temp and mkv == target:
                out_path = target.with_name(f"{target.stem}_muxed_{run_tag}{ext}")
                tmp_out.replace(out_path)
                produced.append(out_path)
            else:
                if not keep_temp and mkv != target:
                    mkv.unlink(missing_ok=True)
                tmp_out.replace(target)
                produced.append(target)
        except Exception:
            tmp_out.unlink(missing_ok=True)
            raise

    if not keep_temp:
        for m4a in temp_m4as:
            m4a.unlink(missing_ok=True)
        for t in raw_tracks:
            t.wav_path.unlink(missing_ok=True)

    return produced
