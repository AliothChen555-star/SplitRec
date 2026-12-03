"""Post-processing: encode captured WAV audio once, remux MKVs to final container."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from splitrec.core.ffmpeg_cmd import build_audio_encode_command, build_remux_command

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
    keep_temp: bool = False,
) -> list[Path]:
    """Remux crash-safe MKV files into final deliverables and optionally mux system audio.

    Only deletes temporary MKV/WAV/M4A files after the corresponding output is verified non-empty.
    """
    ext = "." + target_container.lower().lstrip(".")
    valid_mkvs = [p for p in mkv_paths if p.exists() and p.stat().st_size > 0]
    if not valid_mkvs:
        return []

    audio_m4a: Path | None = None
    has_audio = (
        audio_wav_path is not None
        and audio_wav_path.exists()
        and audio_wav_path.stat().st_size > 44
    )
    if has_audio and audio_wav_path is not None:
        audio_m4a = audio_wav_path.with_suffix(".m4a")
        _run_checked(
            build_audio_encode_command(
                ffmpeg_path=ffmpeg_path,
                wav_path=audio_wav_path,
                m4a_path=audio_m4a,
                sample_rate=audio_sample_rate,
                channels=audio_channels,
                bitrate_kbps=audio_bitrate_kbps,
            )
        )

    final_paths: list[Path] = []
    for mkv in valid_mkvs:
        if ext == ".mkv" and audio_m4a is None:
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
                audio_m4a_path=audio_m4a,
                audio_offset_sec=audio_offset_sec,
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
        if audio_m4a is not None:
            audio_m4a.unlink(missing_ok=True)
        if audio_wav_path is not None:
            audio_wav_path.unlink(missing_ok=True)

    return final_paths
