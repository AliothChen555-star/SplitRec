"""FFmpeg CLI subprocess recording engine with progress parsing, crash watch, and safe stop."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import threading
import time
import uuid
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from splitrec.core.encoder_probe import (
    ProbeReport,
    assign_encoders_for_regions,
    candidates_for_profile,
    probe_encoders,
)
from splitrec.core.ffmpeg_cmd import (
    AudioTrackSpec,
    build_recording_command,
    deduplicate_output_stems,
    format_output_stem,
)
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
    """Thread-safe controller for one multi-region/multi-monitor FFmpeg recording session."""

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

        self._lock = threading.Lock()
        self._cancel_requested = threading.Event()
        self._start_done = threading.Event()
        self._start_done.set()
        self._armed = False
        self._stop_in_progress = False
        self._error_notified = False

        self._state = EngineState.IDLE
        self._proc: subprocess.Popen[bytes] | None = None
        self._config: SessionConfig | None = None
        self._session_dir: Path | None = None
        self._mkv_paths: list[Path] = []
        self._final_paths: list[Path] = []
        self._log_path: Path | None = None
        self._first_error: str | None = None
        self._t_video0: float | None = None
        self._audio_recorder: WasapiLoopbackRecorder | None = None
        self._audio_wav_path: Path | None = None
        self._mic_recorder: MicAudioRecorder | None = None
        self._mic_wav_path: Path | None = None
        self._io_threads: list[threading.Thread] = []
        self._watcher_thread: threading.Thread | None = None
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

    def _notify_error_once(self, message: str) -> None:
        with self._lock:
            if self._error_notified:
                return
            self._error_notified = True
            self._first_error = self._first_error or message
            msg = self._first_error
        self._set_state(EngineState.ERROR)
        if self._on_error:
            self._on_error(msg)

    def _ensure_probe(self, config: SessionConfig) -> ProbeReport:
        if self._probe_report is None:
            needed = candidates_for_profile(config.profile)
            if config.profile.encoder != "auto" and needed:
                needed = needed[:2]
            self._probe_report = probe_encoders(
                self.ffmpeg_path,
                candidates=needed,
                max_concurrency=max(2, len(config.regions)),
                cache_path=self._probe_cache_path,
            )
        return self._probe_report

    def arm(self) -> None:
        """Arm a session before spawning start() so an early stop() cancels it."""
        with self._lock:
            if self._state not in (EngineState.IDLE, EngineState.ERROR):
                raise RuntimeError(f"Cannot arm recording in state {self._state.value}")
            self._armed = True
            self._cancel_requested.clear()
            self._stop_in_progress = False
            self._error_notified = False
            self._first_error = None
        self._set_state(EngineState.PREPARING)

    def start(self, config: SessionConfig, max_frames: int | None = None) -> None:
        cancelled_before_start = False
        with self._lock:
            if self._armed:
                self._armed = False
                if self._cancel_requested.is_set():
                    cancelled_before_start = True
                else:
                    self._start_done.clear()
            else:
                if self._state not in (EngineState.IDLE, EngineState.ERROR):
                    raise RuntimeError(f"Cannot start recording in state {self._state.value}")
                self._cancel_requested.clear()
                self._start_done.clear()
                self._stop_in_progress = False
                self._error_notified = False
                self._first_error = None

            if not cancelled_before_start:
                self._t_video0 = None
                self._config = config
                self._proc = None
                self._mkv_paths = []
                self._final_paths = []
                self._audio_recorder = None
                self._audio_wav_path = None
                self._mic_recorder = None
                self._mic_wav_path = None

        if cancelled_before_start:
            self._set_state(EngineState.IDLE)
            return

        self._set_state(EngineState.PREPARING)
        try:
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

            # Slow step (encoder probe) runs outside _lock so stop() can cancel immediately.
            report = self._ensure_probe(config)
            if self._cancel_requested.is_set():
                self._set_state(EngineState.IDLE)
                return

            encoders = assign_encoders_for_regions(len(enabled), config.profile, report)

            now = datetime.now()
            if config.profile.create_session_subfolder:
                session_dir = config.output_dir / now.strftime("%Y-%m-%d_%H-%M-%S")
            else:
                session_dir = config.output_dir

            ext = "." + config.profile.container.lower().lstrip(".")
            raw_stems = [
                format_output_stem(config.profile.filename_template, r, now) for r in enabled
            ]

            builder = self._source_builder or WinCaptureSourceBuilder(
                config.profile.capture_backend
            )
            fps = effective_fps(config.profile)
            capture_specs = {
                mid: builder.build_capture(mon, fps, config.profile.draw_mouse)  # type: ignore[arg-type]
                for mid, mon in active_monitors.items()
            }

            with self._lock:
                if self._cancel_requested.is_set():
                    self._set_state(EngineState.IDLE)
                    return

                session_dir.mkdir(parents=True, exist_ok=True)
                existing_stems = {
                    p.stem.lower()
                    for p in session_dir.iterdir()
                    if p.is_file() and p.suffix.lower() in {ext, ".mkv"}
                }
                unique_stems = deduplicate_output_stems(raw_stems, existing_stems=existing_stems)
                session_tag = uuid.uuid4().hex[:8]

                self._session_dir = session_dir
                self._mkv_paths = [
                    session_dir / f"._splitrec_tmp_{session_tag}_{i}.mkv"
                    for i in range(len(unique_stems))
                ]
                self._final_paths = [session_dir / f"{stem}{ext}" for stem in unique_stems]
                default_log = session_dir / "ffmpeg.log"
                self._log_path = (
                    default_log
                    if (config.profile.create_session_subfolder and not default_log.exists())
                    else session_dir / f"ffmpeg_{session_tag}.log"
                )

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

                if WasapiLoopbackRecorder.is_available():
                    if config.profile.record_system_audio:
                        rec = WasapiLoopbackRecorder(
                            device_name=config.profile.audio_device,
                            sample_rate=config.profile.audio_sample_rate,
                            channels=config.profile.audio_channels,
                        )
                        wav_path = session_dir / f"._splitrec_sys_{session_tag}.wav"
                        if rec.start(wav_path):
                            self._audio_recorder = rec
                            self._audio_wav_path = wav_path
                    if config.profile.record_mic_audio:
                        mic = MicAudioRecorder(
                            device_name=config.profile.mic_device,
                            sample_rate=config.profile.audio_sample_rate,
                            channels=config.profile.audio_channels,
                        )
                        mic_wav = session_dir / f"._splitrec_mic_{session_tag}.wav"
                        if mic.start(mic_wav):
                            self._mic_recorder = mic
                            self._mic_wav_path = mic_wav

                try:
                    proc = subprocess.Popen(
                        argv,
                        stdin=subprocess.PIPE,
                        stdout=subprocess.PIPE,
                        stderr=subprocess.PIPE,
                        creationflags=CREATE_NO_WINDOW,
                    )
                except OSError as exc:
                    self._stop_audio_recorders_discard()
                    self._first_error = str(exc)
                    raise
                self._proc = proc

            t_out = threading.Thread(target=self._read_progress, args=(proc,), daemon=True)
            t_err = threading.Thread(target=self._drain_stderr, args=(proc,), daemon=True)
            self._io_threads = [t_out, t_err]
            t_out.start()
            t_err.start()

            watcher = threading.Thread(
                target=self._watch_process, args=(proc, t_out, t_err), daemon=True
            )
            self._watcher_thread = watcher
            watcher.start()
        except Exception as exc:  # noqa: BLE001
            self._notify_error_once(str(exc))
            raise
        finally:
            self._start_done.set()

    def _stop_audio_recorders_discard(self) -> None:
        if self._audio_recorder is not None:
            self._audio_recorder.stop()
            self._audio_recorder = None
        if self._mic_recorder is not None:
            self._mic_recorder.stop()
            self._mic_recorder = None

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
                    if self._state == EngineState.PREPARING and not self._cancel_requested.is_set():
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

    def _watch_process(
        self,
        proc: subprocess.Popen[bytes],
        t_out: threading.Thread,
        t_err: threading.Thread,
    ) -> None:
        """Detect unexpected FFmpeg crashes while PREPARING/RECORDING and surface the error."""
        rc = proc.wait()
        t_out.join(timeout=3.0)
        t_err.join(timeout=3.0)
        if self._cancel_requested.is_set():
            return
        with self._lock:
            if self._stop_in_progress or self._proc is not proc:
                return
            unexpected = rc != 0
            if unexpected:
                self._stop_audio_recorders_discard()
                self._proc = None
        if unexpected:
            err = self._first_error or f"FFmpeg 异常退出（退出码 {rc}）"
            self._notify_error_once(err)

    def wait_until_recording(self, timeout: float = 10.0) -> bool:
        """Block caller (non-GUI thread / CLI) until first frame arrives or process exits."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self._state == EngineState.RECORDING:
                return True
            if self._state == EngineState.ERROR:
                return False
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
        """Gracefully stop FFmpeg (or cancel an in-flight/armed start) and remux MKVs once."""
        with self._lock:
            self._cancel_requested.set()
            in_flight = not self._start_done.is_set()
        if in_flight:
            # Wait for any in-flight start() / encoder probe to either abort or populate _proc.
            self._start_done.wait(timeout=max(timeout, 30.0))

        with self._lock:
            if self._stop_in_progress:
                return []
            proc = self._proc
            config = self._config
            failed_error = (
                self._first_error or "Recording failed"
                if self._state == EngineState.ERROR
                else None
            )
            if proc is None or config is None:
                self._stop_audio_recorders_discard()
                if failed_error is not None:
                    raise RuntimeError(failed_error)
                if self._state not in (EngineState.IDLE, EngineState.ERROR):
                    self._set_state(EngineState.IDLE)
                return []
            self._stop_in_progress = True

        self._set_state(EngineState.STOPPING)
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

        for t in self._io_threads:
            t.join(timeout=3.0)
        self._io_threads.clear()

        has_override = bool(override_audio_tracks) or (override_audio_wav is not None)
        tracks: list[AudioTrackSpec] = list(override_audio_tracks or [])

        if self._audio_recorder is not None:
            sys_wav = self._audio_recorder.stop()
            t_sys0 = self._audio_recorder.t_audio0
            self._audio_recorder = None
            if not has_override and sys_wav is not None:
                offset = (
                    t_sys0 - self._t_video0
                    if (t_sys0 is not None and self._t_video0 is not None)
                    else 0.0
                )
                tracks.append(
                    AudioTrackSpec(
                        wav_path=sys_wav,
                        title="System Audio",
                        volume_percent=config.profile.system_audio_volume,
                        offset_sec=offset,
                    )
                )
        if self._mic_recorder is not None:
            mic_wav = self._mic_recorder.stop()
            t_mic0 = self._mic_recorder.t_audio0
            self._mic_recorder = None
            if not has_override and mic_wav is not None:
                offset = (
                    t_mic0 - self._t_video0
                    if (t_mic0 is not None and self._t_video0 is not None)
                    else 0.0
                )
                tracks.append(
                    AudioTrackSpec(
                        wav_path=mic_wav,
                        title="Microphone",
                        volume_percent=config.profile.mic_volume,
                        offset_sec=offset,
                    )
                )
        if not tracks and override_audio_wav is not None:
            tracks.append(
                AudioTrackSpec(
                    wav_path=override_audio_wav,
                    title="System Audio",
                    volume_percent=config.profile.system_audio_volume,
                )
            )

        self._set_state(EngineState.FINALIZING)
        outputs: list[Path] = []
        try:
            outputs = finalize_session(
                ffmpeg_path=self.ffmpeg_path,
                mkv_paths=self._mkv_paths,
                final_paths=self._final_paths,
                target_container=config.profile.container,
                audio_tracks=tracks,
                audio_track_mode=config.profile.audio_track_mode,
                audio_sample_rate=config.profile.audio_sample_rate,
                audio_channels=config.profile.audio_channels,
                audio_bitrate_kbps=config.profile.audio_bitrate_kbps,
            )
        except Exception as exc:  # noqa: BLE001
            self._notify_error_once(str(exc))
            raise
        finally:
            with self._lock:
                self._proc = None
                self._stop_in_progress = False

        if rc != 0 and not outputs:
            err = self._first_error or f"ffmpeg exited with code {rc}"
            self._notify_error_once(err)
            raise RuntimeError(err)

        self._set_state(EngineState.IDLE)
        return outputs
