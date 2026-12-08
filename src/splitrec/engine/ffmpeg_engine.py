"""FFmpeg CLI subprocess recording engine with progress parsing and graceful stop."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from splitrec.core.encoder_probe import (
    ProbeReport,
    assign_encoders_for_regions,
    candidates_for_profile,
    probe_encoders,
)
from splitrec.core.ffmpeg_cmd import AudioTrackSpec, build_recording_command, format_output_stem
from splitrec.core.presets import effective_fps
from splitrec.engine.base import EngineState, RecordingProgress, SessionConfig
from splitrec.engine.postprocess import finalize_session
from splitrec.platform.base import CaptureSourceBuilder
from splitrec.platform.win.capture_source import WinCaptureSourceBuilder
from splitrec.platform.win.loopback import MicAudioRecorder, WasapiLoopbackRecorder

CREATE_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0


def find_ffmpeg(explicit: str | None = None) -> str:
    """Locate ffmpeg executable via explicit arg, env var, bundled dir, or PATH."""
    candidates = [
        explicit,
        os.environ.get("SPLITREC_FFMPEG"),
        str(Path(__file__).resolve().parents[1] / "resources" / "ffmpeg" / "ffmpeg.exe"),
        shutil.which("ffmpeg"),
        r"F:\ffmpeg-master-latest-win64-gpl-shared\bin\ffmpeg.exe",
    ]
    for cand in candidates:
        if cand and Path(cand).exists():
            return str(Path(cand))
    raise FileNotFoundError("ffmpeg executable not found. Set SPLITREC_FFMPEG or install ffmpeg.")


def parse_progress_block(block: dict[str, str]) -> RecordingProgress:
    frame = int(block.get("frame", "0") or 0)
    try:
        fps = float(block.get("fps", "0") or 0.0)
    except ValueError:
        fps = 0.0
    try:
        out_us = int(block.get("out_time_us", "0") or 0)
    except ValueError:
        out_us = 0
    try:
        drop = int(block.get("drop_frames", "0") or 0)
    except ValueError:
        drop = 0
    return RecordingProgress(
        frame=frame,
        fps=fps,
        elapsed_seconds=max(0.0, out_us / 1_000_000.0),
        dropped_frames=max(0, drop),
    )


class FfmpegEngine:
    """Manages one multi-region FFmpeg recording session end to end."""

    def __init__(
        self,
        ffmpeg_path: str | None = None,
        source_builder: CaptureSourceBuilder | None = None,
        probe_report: ProbeReport | None = None,
        probe_cache_path: Path | None = None,
        on_state: Callable[[EngineState], None] | None = None,
        on_progress: Callable[[RecordingProgress], None] | None = None,
        on_error: Callable[[str], None] | None = None,
    ) -> None:
        self.ffmpeg_path = find_ffmpeg(ffmpeg_path)
        self._source_builder = source_builder
        self._probe_report = probe_report
        self._probe_cache_path = probe_cache_path
        self._on_state = on_state
        self._on_progress = on_progress
        self._on_error = on_error

        self._state = EngineState.IDLE
        self._proc: subprocess.Popen[bytes] | None = None
        self._config: SessionConfig | None = None
        self._session_dir: Path | None = None
        self._mkv_paths: list[Path] = []
        self._log_path: Path | None = None
        self._first_error: str | None = None
        self._t_video0: float | None = None
        self._audio_recorder: WasapiLoopbackRecorder | None = None
        self._audio_wav_path: Path | None = None
        self._mic_recorder: MicAudioRecorder | None = None
        self._mic_wav_path: Path | None = None
        self._threads: list[threading.Thread] = []
        self._last_argv: list[str] = []

    @property
    def state(self) -> EngineState:
        return self._state

    @property
    def last_argv(self) -> list[str]:
        return list(self._last_argv)

    @property
    def first_error(self) -> str | None:
        return self._first_error

    @property
    def log_path(self) -> Path | None:
        return self._log_path

    def _set_state(self, new_state: EngineState) -> None:
        self._state = new_state
        if self._on_state:
            self._on_state(new_state)

    def _ensure_probe(self, config: SessionConfig) -> ProbeReport:
        if self._probe_report is None:
            needed = candidates_for_profile(config.profile)
            if config.profile.encoder != "auto" and needed:
                # Explicit encoder chosen: probe it first (+ software fallback) instead of all 14.
                needed = needed[:2]
            self._probe_report = probe_encoders(
                self.ffmpeg_path,
                candidates=needed,
                max_concurrency=max(2, len(config.regions)),
                cache_path=self._probe_cache_path,
            )
        return self._probe_report

    def start(self, config: SessionConfig, max_frames: int | None = None) -> None:
        if self._state not in (EngineState.IDLE, EngineState.ERROR):
            raise RuntimeError(f"Cannot start recording in state {self._state.value}")

        monitors_map = config.resolved_monitors()
        enabled = []
        active_monitors: dict[str, object] = {}
        for r in config.regions:
            if not r.enabled:
                continue
            mon = monitors_map.get(r.monitor_id, config.monitor)
            norm = r.normalized(mon.width, mon.height)
            norm.monitor_id = mon.id
            enabled.append(norm)
            active_monitors[mon.id] = mon
        if not enabled:
            raise ValueError("No enabled regions to record.")

        self._first_error = None
        self._t_video0 = None
        self._config = config
        self._set_state(EngineState.PREPARING)

        now = datetime.now()
        if config.profile.create_session_subfolder:
            self._session_dir = config.output_dir / now.strftime("%Y-%m-%d_%H-%M-%S")
        else:
            self._session_dir = config.output_dir
        self._session_dir.mkdir(parents=True, exist_ok=True)

        self._mkv_paths = [
            self._session_dir
            / f"{format_output_stem(config.profile.filename_template, r, now)}.mkv"
            for r in enabled
        ]
        self._log_path = self._session_dir / "ffmpeg.log"

        report = self._ensure_probe(config)
        encoders = assign_encoders_for_regions(len(enabled), config.profile, report)

        builder = self._source_builder or WinCaptureSourceBuilder(config.profile.capture_backend)
        fps = effective_fps(config.profile)
        capture_specs = {
            mid: builder.build_capture(mon, fps, config.profile.draw_mouse)  # type: ignore[arg-type]
            for mid, mon in active_monitors.items()
        }

        argv = build_recording_command(
            ffmpeg_path=self.ffmpeg_path,
            capture_spec=capture_specs,
            regions=enabled,
            profile=config.profile,
            encoders=encoders,
            output_paths=self._mkv_paths,
            max_frames=max_frames,
        )
        self._last_argv = argv

        # Optional system audio loopback + microphone capture (Windows via PyAudioWPatch)
        self._audio_recorder = None
        self._audio_wav_path = None
        self._mic_recorder = None
        self._mic_wav_path = None
        if WasapiLoopbackRecorder.is_available():
            if config.profile.record_system_audio:
                rec = WasapiLoopbackRecorder(
                    device_name=config.profile.audio_device,
                    sample_rate=config.profile.audio_sample_rate,
                    channels=config.profile.audio_channels,
                )
                wav_path = self._session_dir / "_system_audio.wav"
                if rec.start(wav_path):
                    self._audio_recorder = rec
                    self._audio_wav_path = wav_path
            if config.profile.record_mic_audio:
                mic = MicAudioRecorder(
                    device_name=config.profile.mic_device,
                    sample_rate=config.profile.audio_sample_rate,
                    channels=config.profile.audio_channels,
                )
                mic_wav = self._session_dir / "_mic_audio.wav"
                if mic.start(mic_wav):
                    self._mic_recorder = mic
                    self._mic_wav_path = mic_wav

        try:
            self._proc = subprocess.Popen(
                argv,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                creationflags=CREATE_NO_WINDOW,
            )
        except OSError as exc:
            if self._audio_recorder:
                self._audio_recorder.stop()
            if self._mic_recorder:
                self._mic_recorder.stop()
            self._first_error = str(exc)
            self._set_state(EngineState.ERROR)
            if self._on_error:
                self._on_error(self._first_error)
            raise

        t_out = threading.Thread(target=self._read_progress, args=(self._proc,), daemon=True)
        t_err = threading.Thread(target=self._drain_stderr, args=(self._proc,), daemon=True)
        self._threads = [t_out, t_err]
        t_out.start()
        t_err.start()

    def _read_progress(self, proc: subprocess.Popen[bytes]) -> None:
        assert proc.stdout is not None
        block: dict[str, str] = {}
        for raw in proc.stdout:
            line = raw.decode("utf-8", "replace").strip()
            if "=" not in line:
                continue
            k, _, v = line.partition("=")
            block[k] = v
            if k == "progress":
                prog = parse_progress_block(block)
                if prog.frame > 0 and self._t_video0 is None:
                    self._t_video0 = time.perf_counter()
                    if self._state == EngineState.PREPARING:
                        self._set_state(EngineState.RECORDING)
                if self._on_progress:
                    self._on_progress(prog)
                block.clear()

    def _drain_stderr(self, proc: subprocess.Popen[bytes]) -> None:
        assert proc.stderr is not None
        assert self._log_path is not None
        with self._log_path.open("wb") as log_file:
            for raw in proc.stderr:
                log_file.write(raw)
                if self._first_error is None:
                    text = raw.decode("utf-8", "replace").strip()
                    low = text.lower()
                    if text and any(
                        tok in low
                        for tok in ("error", "denied", "failed", "invalid", "not permitted")
                    ):
                        self._first_error = text[:300]

    def wait_until_recording(self, timeout: float = 10.0) -> bool:
        """Block caller (non-GUI thread / CLI) until first frame arrives or process exits."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self._state == EngineState.RECORDING:
                return True
            if self._proc is not None and self._proc.poll() is not None:
                return False
            time.sleep(0.05)
        return self._state == EngineState.RECORDING

    def stop(
        self,
        timeout: float = 10.0,
        override_audio_wav: Path | None = None,
        override_audio_tracks: list[AudioTrackSpec] | None = None,
    ) -> list[Path]:
        """Gracefully stop FFmpeg with 'q' on stdin, then remux MKVs to final container."""
        if self._proc is None or self._config is None:
            return []

        self._set_state(EngineState.STOPPING)
        proc = self._proc
        if proc.poll() is None and proc.stdin is not None:
            try:
                proc.stdin.write(b"q")
                proc.stdin.flush()
                proc.stdin.close()
            except OSError:
                pass
        try:
            rc = proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            proc.terminate()
            try:
                rc = proc.wait(timeout=3.0)
            except subprocess.TimeoutExpired:
                proc.kill()
                rc = proc.wait()

        for t in self._threads:
            t.join(timeout=3.0)
        self._threads.clear()

        tracks: list[AudioTrackSpec] = list(override_audio_tracks or [])
        if self._audio_recorder is not None:
            sys_wav = self._audio_recorder.stop()
            if not tracks and override_audio_wav is None and sys_wav is not None:
                offset = (
                    (self._audio_recorder.t_audio0 - self._t_video0)
                    if (self._audio_recorder.t_audio0 is not None and self._t_video0 is not None)
                    else 0.0
                )
                tracks.append(
                    AudioTrackSpec(
                        wav_path=sys_wav,
                        title="System Audio",
                        volume_percent=self._config.profile.system_audio_volume,
                        offset_sec=offset,
                    )
                )
        if self._mic_recorder is not None:
            mic_wav = self._mic_recorder.stop()
            if not tracks and override_audio_wav is None and mic_wav is not None:
                offset = (
                    (self._mic_recorder.t_audio0 - self._t_video0)
                    if (self._mic_recorder.t_audio0 is not None and self._t_video0 is not None)
                    else 0.0
                )
                tracks.append(
                    AudioTrackSpec(
                        wav_path=mic_wav,
                        title="Microphone",
                        volume_percent=self._config.profile.mic_volume,
                        offset_sec=offset,
                    )
                )
        if not tracks and override_audio_wav is not None:
            tracks.append(
                AudioTrackSpec(
                    wav_path=override_audio_wav,
                    title="System Audio",
                    volume_percent=self._config.profile.system_audio_volume,
                )
            )

        self._set_state(EngineState.FINALIZING)
        outputs: list[Path] = []
        try:
            outputs = finalize_session(
                ffmpeg_path=self.ffmpeg_path,
                mkv_paths=self._mkv_paths,
                target_container=self._config.profile.container,
                audio_tracks=tracks,
                audio_track_mode=self._config.profile.audio_track_mode,
                audio_sample_rate=self._config.profile.audio_sample_rate,
                audio_channels=self._config.profile.audio_channels,
                audio_bitrate_kbps=self._config.profile.audio_bitrate_kbps,
            )
        except Exception as exc:  # noqa: BLE001
            self._first_error = self._first_error or str(exc)
            self._set_state(EngineState.ERROR)
            if self._on_error:
                self._on_error(self._first_error)
            raise
        finally:
            self._proc = None

        if rc != 0 and not outputs:
            err = self._first_error or f"ffmpeg exited with code {rc}"
            self._set_state(EngineState.ERROR)
            if self._on_error:
                self._on_error(err)
            raise RuntimeError(err)

        self._set_state(EngineState.IDLE)
        return outputs
