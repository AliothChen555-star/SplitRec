"""Post-processing: per-region duration sync, AAC encode/mix cache, and crash-safe publishing."""

from __future__ import annotations

import json
import os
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


def _probe_duration_ffprobe(ffmpeg_path: str, video_path: Path) -> tuple[float | None, str]:
    """Probe video duration via ffprobe; returns (duration_sec, error_reason)."""
    ffprobe = _find_ffprobe(ffmpeg_path)
    if not ffprobe:
        return None, "ffprobe not found"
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
    except (OSError, subprocess.SubprocessError) as exc:
        return None, f"ffprobe error: {exc}"
    if p.returncode != 0:
        err = p.stderr.decode("utf-8", "replace").strip()
        return None, f"ffprobe exit={p.returncode}: {err[:200]}"
    try:
        data = json.loads(p.stdout.decode("utf-8", "replace"))
    except ValueError as exc:
        return None, f"ffprobe invalid json: {exc}"

    for stream in data.get("streams", []):
        raw_dur = stream.get("duration")
        if raw_dur not in (None, "N/A", ""):
            try:
                val = float(raw_dur)
                if val > 0:
                    return val, ""
            except ValueError:
                pass
    fmt_dur = data.get("format", {}).get("duration")
    if fmt_dur not in (None, "N/A", ""):
        try:
            val = float(fmt_dur)
            if val > 0:
                return val, ""
        except ValueError:
            pass
    return None, "ffprobe returned no positive duration"


def _probe_duration_ffmpeg(ffmpeg_path: str, video_path: Path) -> tuple[float | None, str]:
    """Fallback duration probe: decode video to null output and read out_time_us at progress=end."""
    try:
        p = subprocess.run(
            [
                ffmpeg_path,
                "-hide_banner",
                "-nostats",
                "-loglevel",
                "error",
                "-i",
                str(video_path),
                "-map",
                "0:v:0",
                "-f",
                "null",
                "-progress",
                "pipe:1",
                "-",
            ],
            capture_output=True,
            timeout=120.0,
            creationflags=CREATE_NO_WINDOW,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return None, f"ffmpeg fallback error: {exc}"
    if p.returncode != 0:
        err = p.stderr.decode("utf-8", "replace").strip()
        return None, f"ffmpeg fallback exit={p.returncode}: {err[:200]}"

    block: dict[str, str] = {}
    end_us: int | None = None
    for raw_line in p.stdout.decode("utf-8", "replace").splitlines():
        line = raw_line.strip()
        if "=" not in line:
            continue
        k, _, v = line.partition("=")
        block[k] = v
        if k == "progress":
            if v == "end":
                raw_us = block.get("out_time_us") or block.get("out_time_ms")
                if raw_us and raw_us != "N/A":
                    try:
                        val = int(raw_us)
                        if val > 0:
                            end_us = val
                    except ValueError:
                        pass
            block.clear()
    if end_us is not None and end_us > 0:
        return end_us / 1_000_000.0, ""
    return None, "ffmpeg fallback produced no positive out_time_us at progress=end"


def _probe_video_duration_strict(ffmpeg_path: str, video_path: Path) -> float:
    """Return authoritative video duration using ffprobe first, then ffmpeg null-decode fallback."""
    dur, err_fp = _probe_duration_ffprobe(ffmpeg_path, video_path)
    if dur is not None and dur > 0:
        return dur
    dur_ff, err_ff = _probe_duration_ffmpeg(ffmpeg_path, video_path)
    if dur_ff is not None and dur_ff > 0:
        return dur_ff
    raise RuntimeError(
        f"无法探测视频时长 ({video_path}): ffprobe={err_fp}; ffmpeg={err_ff}"
    )


def _format_recoverable_paths(
    mkvs: list[Path],
    temps: list[Path],
    wavs: list[Path],
) -> str:
    parts: list[str] = []
    existing_mkvs = [str(p) for p in mkvs if p.exists()]
    existing_temps = [str(p) for p in temps if p.exists()]
    existing_wavs = [str(p) for p in wavs if p.exists()]
    if existing_mkvs:
        parts.append("原片 MKV: " + ", ".join(existing_mkvs))
    if existing_temps:
        parts.append("已完成封装临时件: " + ", ".join(existing_temps))
    if existing_wavs:
        parts.append("原始音频 WAV: " + ", ".join(existing_wavs))
    return "；".join(parts) if parts else "无"


def _publish_unique(src: Path, desired_target: Path) -> Path:
    """Atomically publish src via os.rename(), retrying _2/_3 on FileExistsError."""
    stem = desired_target.stem
    suffix = desired_target.suffix
    parent = desired_target.parent
    candidate = desired_target
    counter = 2
    while True:
        if sys.platform != "win32" and candidate.exists():
            candidate = parent / f"{stem}_{counter}{suffix}"
            counter += 1
            continue
        try:
            os.rename(src, candidate)
            return candidate
        except FileExistsError:
            candidate = parent / f"{stem}_{counter}{suffix}"
            counter += 1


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


def _encode_audio_for_duration(
    ffmpeg_path: str,
    valid_tracks: list[AudioTrackSpec],
    audio_track_mode: str,
    audio_sample_rate: int,
    audio_channels: int,
    audio_bitrate_kbps: int,
    target_duration_sec: float,
    run_tag: str,
    cache_slot: int,
    temp_m4as: list[Path],
) -> list[MuxAudioInput]:
    """Encode or mix audio tracks aligned strictly to one region's video duration."""
    mux_inputs: list[MuxAudioInput] = []
    if len(valid_tracks) == 1:
        t = valid_tracks[0]
        m4a = t.wav_path.with_name(f"._splitrec_a_{run_tag}_{cache_slot}_0.m4a")
        trim_s = -t.offset_sec if t.offset_sec <= -0.005 else 0.0
        delay_s = t.offset_sec if t.offset_sec >= 0.005 else 0.0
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
                delay_start_sec=delay_s,
                target_duration_sec=target_duration_sec,
            )
        )
        temp_m4as.append(m4a)
        mux_inputs.append(MuxAudioInput(path=m4a, title=t.title, offset_sec=0.0))
    elif len(valid_tracks) > 1 and audio_track_mode == "mixed":
        m4a = valid_tracks[0].wav_path.with_name(f"._splitrec_mix_{run_tag}_{cache_slot}.m4a")
        _run_checked(
            build_audio_mix_command(
                ffmpeg_path=ffmpeg_path,
                tracks=valid_tracks,
                m4a_path=m4a,
                sample_rate=audio_sample_rate,
                channels=audio_channels,
                bitrate_kbps=audio_bitrate_kbps,
                target_duration_sec=target_duration_sec,
            )
        )
        temp_m4as.append(m4a)
        mux_inputs.append(MuxAudioInput(path=m4a, title="Mixed Audio", offset_sec=0.0))
    elif len(valid_tracks) > 1:
        for idx, t in enumerate(valid_tracks):
            m4a = t.wav_path.with_name(f"._splitrec_a_{run_tag}_{cache_slot}_{idx}.m4a")
            trim_s = -t.offset_sec if t.offset_sec <= -0.005 else 0.0
            delay_s = t.offset_sec if t.offset_sec >= 0.005 else 0.0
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
                    delay_start_sec=delay_s,
                    target_duration_sec=target_duration_sec,
                )
            )
            temp_m4as.append(m4a)
            mux_inputs.append(MuxAudioInput(path=m4a, title=t.title, offset_sec=0.0))
    return mux_inputs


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

    Safe publish order per region:
    1. Write and verify temporary remuxed file;
    2. Publish final file via os.rename() (retrying _2/_3 on FileExistsError);
    3. Remove that region's source MKV only after publishing succeeds.
    On publish or probe failure, source MKVs, verified temp outputs, and WAVs are preserved.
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
    raw_wavs = [t.wav_path for t in raw_tracks]

    # Step 0: Probe each region's authoritative video duration BEFORE mutating any files.
    region_durations: list[float] = []
    if valid_tracks:
        for mkv, _target in valid_pairs:
            try:
                dur = _probe_video_duration_strict(ffmpeg_path, mkv)
            except Exception as exc:  # noqa: BLE001
                preserved = _format_recoverable_paths(
                    mkvs=[m for m, _ in valid_pairs],
                    temps=[],
                    wavs=raw_wavs,
                )
                raise RuntimeError(
                    f"音视频时长探测失败，已保留原片和音频文件（{preserved}）：{exc}"
                ) from exc
            region_durations.append(dur)

    run_tag = uuid.uuid4().hex[:8]
    aac_cache: dict[float, list[MuxAudioInput]] = {}
    temp_m4as: list[Path] = []
    produced: list[Path] = []

    for idx, (mkv, target) in enumerate(valid_pairs):
        mux_inputs: list[MuxAudioInput] = []
        if valid_tracks:
            region_dur = region_durations[idx]
            dur_key = round(region_dur, 3)
            if dur_key not in aac_cache:
                aac_cache[dur_key] = _encode_audio_for_duration(
                    ffmpeg_path=ffmpeg_path,
                    valid_tracks=valid_tracks,
                    audio_track_mode=audio_track_mode,
                    audio_sample_rate=audio_sample_rate,
                    audio_channels=audio_channels,
                    audio_bitrate_kbps=audio_bitrate_kbps,
                    target_duration_sec=region_dur,
                    run_tag=run_tag,
                    cache_slot=len(aac_cache),
                    temp_m4as=temp_m4as,
                )
            mux_inputs = aac_cache[dur_key]

        remaining_mkvs = [m for m, _ in valid_pairs[idx:]]
        if ext == ".mkv" and not mux_inputs:
            if mkv == target:
                produced.append(target)
                continue
            if keep_temp:
                tmp_copy = target.with_name(f"._splitrec_copy_{run_tag}_{idx}{ext}")
                try:
                    shutil.copy2(mkv, tmp_copy)
                    published = _publish_unique(tmp_copy, target)
                except Exception as exc:  # noqa: BLE001
                    recoverable = _format_recoverable_paths(remaining_mkvs, [tmp_copy], raw_wavs)
                    raise RuntimeError(
                        f"发布成片失败（{exc}），已保留可恢复文件：{recoverable}"
                    ) from exc
                produced.append(published)
            else:
                try:
                    published = _publish_unique(mkv, target)
                except Exception as exc:  # noqa: BLE001
                    recoverable = _format_recoverable_paths(remaining_mkvs, [], raw_wavs)
                    raise RuntimeError(
                        f"发布成片失败（{exc}），已保留可恢复文件：{recoverable}"
                    ) from exc
                produced.append(published)
            continue

        # 1. Write & verify temporary remux output.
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
        except Exception as exc:  # noqa: BLE001
            tmp_out.unlink(missing_ok=True)
            recoverable = _format_recoverable_paths(remaining_mkvs, [], raw_wavs)
            raise RuntimeError(
                f"封装失败（{exc}），已保留可恢复文件：{recoverable}"
            ) from exc

        # 2. Publish verified temp output (keep mkv, tmp_out, and WAVs on failure).
        try:
            if keep_temp and mkv == target:
                desired = target.with_name(f"{target.stem}_muxed{ext}")
                published = _publish_unique(tmp_out, desired)
            elif mkv == target:
                os.replace(tmp_out, target)
                published = target
            else:
                published = _publish_unique(tmp_out, target)
        except Exception as exc:  # noqa: BLE001
            recoverable = _format_recoverable_paths(remaining_mkvs, [tmp_out], raw_wavs)
            raise RuntimeError(
                f"发布成片失败（{exc}），已保留可恢复文件：{recoverable}"
            ) from exc

        # 3. Clean up this region's source MKV ONLY AFTER publishing succeeded.
        if not keep_temp and mkv != published:
            mkv.unlink(missing_ok=True)
        produced.append(published)

    if not keep_temp:
        for m4a in temp_m4as:
            m4a.unlink(missing_ok=True)
        for t in raw_tracks:
            t.wav_path.unlink(missing_ok=True)

    return produced
