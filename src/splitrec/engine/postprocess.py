"""Post-processing: encode/mix captured WAV audio tracks once, remux MKVs to final container."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from splitrec.core.ffmpeg_cmd import (
    AudioTrackSpec,
    MuxAudioInput,
    build_audio_encode_command,
    build_audio_mix_command,
    build_remux_command,
)

CREATE_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0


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
) -> list[Path]:
    """Remux crash-safe MKV files into final deliverables and optionally mux 1+ audio tracks.

    Supports:
    - 0 tracks: lossless video remux
    - 1 track: volume-adjusted AAC encode once -> stream-copy into each region file
    - 2+ tracks + 'mixed': mix with per-track volume & relative offset into 1 AAC track
    - 2+ tracks + 'separate': encode each track independently and mux all tracks with titles
    """
    ext = "." + target_container.lower().lstrip(".")
    valid_mkvs = [p for p in mkv_paths if p.exists() and p.stat().st_size > 0]
    if not valid_mkvs:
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

    mux_inputs: list[MuxAudioInput] = []
    temp_m4as: list[Path] = []

    if len(valid_tracks) == 1:
        t = valid_tracks[0]
        m4a = t.wav_path.with_suffix(".m4a")
        _run_checked(
            build_audio_encode_command(
                ffmpeg_path=ffmpeg_path,
                wav_path=t.wav_path,
                m4a_path=m4a,
                sample_rate=audio_sample_rate,
                channels=audio_channels,
                bitrate_kbps=audio_bitrate_kbps,
                volume_percent=t.volume_percent,
            )
        )
        temp_m4as.append(m4a)
        mux_inputs.append(MuxAudioInput(path=m4a, title=t.title, offset_sec=t.offset_sec))
    elif len(valid_tracks) > 1 and audio_track_mode == "mixed":
        m4a = valid_tracks[0].wav_path.with_name("_mixed_audio.m4a")
        _run_checked(
            build_audio_mix_command(
                ffmpeg_path=ffmpeg_path,
                tracks=valid_tracks,
                m4a_path=m4a,
                sample_rate=audio_sample_rate,
                channels=audio_channels,
                bitrate_kbps=audio_bitrate_kbps,
            )
        )
        temp_m4as.append(m4a)
        base_offset = min(t.offset_sec for t in valid_tracks)
        mux_inputs.append(MuxAudioInput(path=m4a, title="Mixed Audio", offset_sec=base_offset))
    elif len(valid_tracks) > 1:
        for idx, t in enumerate(valid_tracks):
            m4a = t.wav_path.with_name(f"_track_{idx}.m4a")
            _run_checked(
                build_audio_encode_command(
                    ffmpeg_path=ffmpeg_path,
                    wav_path=t.wav_path,
                    m4a_path=m4a,
                    sample_rate=audio_sample_rate,
                    channels=audio_channels,
                    bitrate_kbps=audio_bitrate_kbps,
                    volume_percent=t.volume_percent,
                )
            )
            temp_m4as.append(m4a)
            mux_inputs.append(MuxAudioInput(path=m4a, title=t.title, offset_sec=t.offset_sec))

    final_paths: list[Path] = []
    for mkv in valid_mkvs:
        if ext == ".mkv" and not mux_inputs:
            final_paths.append(mkv)
            continue

        out = mkv.with_suffix(ext)
        if out == mkv:
            out = mkv.with_name(f"{mkv.stem}_muxed{ext}")

        _run_checked(
            build_remux_command(
                ffmpeg_path=ffmpeg_path,
                mkv_path=mkv,
                out_path=out,
                audio_tracks=mux_inputs,
            )
        )
        if not out.exists() or out.stat().st_size == 0:
            raise RuntimeError(f"Remux produced empty output: {out}")

        if not keep_temp:
            mkv.unlink(missing_ok=True)
            if out.name.endswith(f"_muxed{ext}"):
                final_target = mkv
                out.replace(final_target)
                out = final_target
        final_paths.append(out)

    if not keep_temp:
        for m4a in temp_m4as:
            m4a.unlink(missing_ok=True)
        for t in raw_tracks:
            t.wav_path.unlink(missing_ok=True)

    return final_paths
