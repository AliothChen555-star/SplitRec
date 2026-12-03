"""Windows WASAPI loopback system audio recorder with silence-gap padding."""

from __future__ import annotations

import contextlib
import queue
import threading
import time
import wave
from pathlib import Path
from typing import Any


class WasapiLoopbackRecorder:
    """Capture system output audio via PyAudioWPatch WASAPI loopback into a gapless PCM WAV.

    WASAPI loopback emits no packets during silence. A master-clock writer thread pads
    silence whenever the stream lags behind real time, keeping the audio timeline locked
    to wall-clock time for accurate post-muxing with video.
    """

    def __init__(
        self,
        device_name: str = "default",
        sample_rate: int = 48000,
        channels: int = 2,
    ) -> None:
        self.device_name = device_name
        self.sample_rate = sample_rate
        self.channels = channels
        self.t_audio0: float | None = None
        self.output_path: Path | None = None
        self.last_error: str | None = None

        self._pa: Any = None
        self._stream: Any = None
        self._queue: queue.Queue[bytes] = queue.Queue(maxsize=256)
        self._running = threading.Event()
        self._writer_thread: threading.Thread | None = None
        self._actual_rate: int = sample_rate
        self._actual_channels: int = channels

    @staticmethod
    def is_available() -> bool:
        try:
            import pyaudiowpatch  # noqa: F401
        except ImportError:
            return False
        return True

    @staticmethod
    def list_devices() -> list[tuple[str, str]]:
        try:
            import pyaudiowpatch as pyaudio
        except ImportError:
            return []
        pa = pyaudio.PyAudio()
        try:
            devices = []
            for dev in pa.get_loopback_device_info_generator():
                devices.append((str(dev["index"]), str(dev["name"])))
            return devices
        except OSError:
            return []
        finally:
            pa.terminate()

    def _pick_device(self, pa: Any, pyaudio: Any) -> dict[str, Any]:
        if self.device_name and self.device_name != "default":
            for dev in pa.get_loopback_device_info_generator():
                if self.device_name.lower() in str(dev["name"]).lower():
                    return dev
        wasapi = pa.get_host_api_info_by_type(pyaudio.paWASAPI)
        default_out = pa.get_device_info_by_index(wasapi["defaultOutputDevice"])
        if default_out.get("isLoopbackDevice"):
            return default_out
        for dev in pa.get_loopback_device_info_generator():
            if default_out["name"] in dev["name"]:
                return dev
        return pa.get_default_wasapi_loopback()

    def start(self, wav_path: Path) -> bool:
        """Start loopback capture. Returns False (setting last_error) if unavailable."""
        try:
            import pyaudiowpatch as pyaudio
        except ImportError:
            self.last_error = "PyAudioWPatch is not installed"
            return False

        self.output_path = wav_path
        self.last_error = None
        pa = pyaudio.PyAudio()
        try:
            dev = self._pick_device(pa, pyaudio)
            self._actual_rate = int(dev["defaultSampleRate"])
            self._actual_channels = max(1, min(2, int(dev["maxInputChannels"])))
            self._running.set()
            self.t_audio0 = time.perf_counter()

            def _callback(in_data: bytes, _frame_count: int, _time_info: Any, _status: int):
                if self._running.is_set() and in_data:
                    with contextlib.suppress(queue.Full):
                        self._queue.put_nowait(in_data)
                return (None, pyaudio.paContinue)

            self._stream = pa.open(
                format=pyaudio.paInt16,
                channels=self._actual_channels,
                rate=self._actual_rate,
                input=True,
                input_device_index=dev["index"],
                frames_per_buffer=1024,
                stream_callback=_callback,
            )
            self._pa = pa
            self._writer_thread = threading.Thread(
                target=self._writer_loop, args=(wav_path,), daemon=True
            )
            self._writer_thread.start()
            self._stream.start_stream()
            return True
        except Exception as exc:  # noqa: BLE001
            self.last_error = str(exc)
            self._running.clear()
            pa.terminate()
            return False

    def _writer_loop(self, wav_path: Path) -> None:
        wav_path.parent.mkdir(parents=True, exist_ok=True)
        frame_bytes = self._actual_channels * 2  # int16 = 2 bytes/sample
        rate = self._actual_rate
        t0 = self.t_audio0 or time.perf_counter()
        written_frames = 0
        silence_threshold = int(rate * 0.06)  # 60 ms lag => Windows is silent
        jitter_margin = int(rate * 0.02)

        with wave.open(str(wav_path), "wb") as wf:
            wf.setnchannels(self._actual_channels)
            wf.setsampwidth(2)
            wf.setframerate(rate)
            while self._running.is_set() or not self._queue.empty():
                try:
                    chunk = self._queue.get(timeout=0.02)
                    wf.writeframes(chunk)
                    written_frames += len(chunk) // frame_bytes
                except queue.Empty:
                    pass
                if self._running.is_set():
                    expected = int((time.perf_counter() - t0) * rate)
                    lag = expected - written_frames
                    if lag > silence_threshold and self._queue.empty():
                        pad = lag - jitter_margin
                        if pad > 0:
                            wf.writeframes(b"\x00" * (pad * frame_bytes))
                            written_frames += pad

    def stop(self) -> Path | None:
        self._running.clear()
        if self._stream is not None:
            try:
                self._stream.stop_stream()
                self._stream.close()
            except OSError:
                pass
            self._stream = None
        if self._writer_thread is not None:
            self._writer_thread.join(timeout=5.0)
            self._writer_thread = None
        if self._pa is not None:
            with contextlib.suppress(OSError):
                self._pa.terminate()
            self._pa = None
        if self.output_path and self.output_path.exists() and self.output_path.stat().st_size > 44:
            return self.output_path
        return None
