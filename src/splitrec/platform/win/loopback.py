"""Windows WASAPI loopback system audio recorder with silence-gap padding."""

from __future__ import annotations

import contextlib
import math
import queue
import struct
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


class WasapiLevelMonitor:
    """Lightweight WASAPI loopback amplitude monitor (0.0..1.0) for the UI level meter."""

    def __init__(self) -> None:
        self._pa: Any = None
        self._stream: Any = None
        self._level: float = 0.0
        self._last_packet_time: float = 0.0
        self._active = False

    @property
    def active(self) -> bool:
        return self._active

    def start(self, device_name: str = "default") -> bool:
        self.stop()
        try:
            import pyaudiowpatch as pyaudio
        except ImportError:
            return False

        pa = pyaudio.PyAudio()
        try:
            helper = WasapiLoopbackRecorder(device_name=device_name)
            dev = helper._pick_device(pa, pyaudio)
            rate = int(dev["defaultSampleRate"])
            channels = max(1, min(2, int(dev["maxInputChannels"])))

            def _cb(in_data: bytes, _frames: int, _ti: Any, _st: int):
                if in_data:
                    n = len(in_data) // 2
                    if n > 0:
                        # Subsample every 4th int16 sample for tiny CPU overhead
                        samples = struct.unpack(f"<{n}h", in_data)[::4]
                        rms = math.sqrt(sum(s * s for s in samples) / max(1, len(samples)))
                        norm = min(1.0, (rms / 32768.0) * 4.2)
                        # Fast attack, smooth decay
                        self._level = max(norm, self._level * 0.65)
                        self._last_packet_time = time.perf_counter()
                return (None, pyaudio.paContinue)

            self._stream = pa.open(
                format=pyaudio.paInt16,
                channels=channels,
                rate=rate,
                input=True,
                input_device_index=dev["index"],
                frames_per_buffer=1024,
                stream_callback=_cb,
            )
            self._pa = pa
            self._active = True
            self._level = 0.0
            self._last_packet_time = time.perf_counter()
            self._stream.start_stream()
            return True
        except Exception:  # noqa: BLE001
            with contextlib.suppress(OSError):
                pa.terminate()
            self._pa = None
            self._stream = None
            self._active = False
            return False

    def read_level(self) -> float:
        """Return current smoothed amplitude in [0.0, 1.0], decaying during WASAPI silence."""
        if not self._active:
            return 0.0
        dt = time.perf_counter() - self._last_packet_time
        if dt > 0.08:
            # WASAPI stops callbacks when silent; decay smoothly to 0.
            self._level *= max(0.0, 1.0 - dt * 4.5)
            if self._level < 0.01:
                self._level = 0.0
        return max(0.0, min(1.0, self._level))

    def stop(self) -> None:
        self._active = False
        self._level = 0.0
        if self._stream is not None:
            with contextlib.suppress(OSError):
                self._stream.stop_stream()
                self._stream.close()
            self._stream = None
        if self._pa is not None:
            with contextlib.suppress(OSError):
                self._pa.terminate()
            self._pa = None


class MicAudioRecorder:
    """Capture Windows microphone input via PyAudioWPatch into a continuous PCM WAV."""

    def __init__(
        self,
        device_name: str = "default",
        sample_rate: int = 48000,
        channels: int = 1,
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
    def list_devices() -> list[tuple[str, str]]:
        """Return unique non-loopback microphone input devices [(index_str, name), ...]."""
        try:
            import pyaudiowpatch as pyaudio
        except ImportError:
            return []
        pa = pyaudio.PyAudio()
        try:
            seen: set[str] = set()
            devices: list[tuple[str, str]] = []
            # Prefer WASAPI host API first to avoid duplicate MME/DirectSound entries.
            wasapi_idx: int | None = None
            with contextlib.suppress(OSError):
                wasapi_idx = int(pa.get_host_api_info_by_type(pyaudio.paWASAPI)["index"])

            all_infos = [pa.get_device_info_by_index(i) for i in range(pa.get_device_count())]
            if wasapi_idx is not None:
                ordered = [d for d in all_infos if d.get("hostApi") == wasapi_idx]
            else:
                ordered = all_infos

            for dev in ordered:
                if int(dev.get("maxInputChannels", 0)) <= 0:
                    continue
                if dev.get("isLoopbackDevice"):
                    continue
                name = str(dev["name"]).strip()
                if name and name not in seen:
                    seen.add(name)
                    devices.append((str(dev["index"]), name))
            return devices
        except OSError:
            return []
        finally:
            pa.terminate()

    def _pick_device(self, pa: Any, pyaudio: Any) -> dict[str, Any]:
        wasapi_idx: int | None = None
        with contextlib.suppress(OSError):
            wasapi_idx = int(pa.get_host_api_info_by_type(pyaudio.paWASAPI)["index"])

        if self.device_name and self.device_name != "default":
            for i in range(pa.get_device_count()):
                dev = pa.get_device_info_by_index(i)
                if (
                    int(dev.get("maxInputChannels", 0)) > 0
                    and not dev.get("isLoopbackDevice")
                    and (wasapi_idx is None or dev.get("hostApi") == wasapi_idx)
                    and self.device_name.lower() in str(dev["name"]).lower()
                ):
                    return dev

        if wasapi_idx is not None:
            wasapi = pa.get_host_api_info_by_index(wasapi_idx)
            def_in = int(wasapi.get("defaultInputDevice", -1))
            if def_in >= 0:
                return pa.get_device_info_by_index(def_in)
        return pa.get_default_input_device_info()

    def start(self, wav_path: Path) -> bool:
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

            def _callback(in_data: bytes, _frame_count: int, _ti: Any, _st: int):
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
            with contextlib.suppress(OSError):
                pa.terminate()
            return False

    def _writer_loop(self, wav_path: Path) -> None:
        wav_path.parent.mkdir(parents=True, exist_ok=True)
        with wave.open(str(wav_path), "wb") as wf:
            wf.setnchannels(self._actual_channels)
            wf.setsampwidth(2)
            wf.setframerate(self._actual_rate)
            while self._running.is_set() or not self._queue.empty():
                try:
                    chunk = self._queue.get(timeout=0.05)
                    wf.writeframes(chunk)
                except queue.Empty:
                    pass

    def stop(self) -> Path | None:
        self._running.clear()
        if self._stream is not None:
            with contextlib.suppress(OSError):
                self._stream.stop_stream()
                self._stream.close()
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


class MicLevelMonitor:
    """Lightweight microphone RMS amplitude monitor (0.0..1.0) for the UI level meter."""

    def __init__(self) -> None:
        self._pa: Any = None
        self._stream: Any = None
        self._level: float = 0.0
        self._last_packet_time: float = 0.0
        self._active = False

    def start(self, device_name: str = "default") -> bool:
        self.stop()
        try:
            import pyaudiowpatch as pyaudio
        except ImportError:
            return False

        pa = pyaudio.PyAudio()
        try:
            helper = MicAudioRecorder(device_name=device_name)
            dev = helper._pick_device(pa, pyaudio)
            rate = int(dev["defaultSampleRate"])
            channels = max(1, min(2, int(dev["maxInputChannels"])))

            def _cb(in_data: bytes, _frames: int, _ti: Any, _st: int):
                if in_data:
                    n = len(in_data) // 2
                    if n > 0:
                        samples = struct.unpack(f"<{n}h", in_data)[::4]
                        rms = math.sqrt(sum(s * s for s in samples) / max(1, len(samples)))
                        norm = min(1.0, (rms / 32768.0) * 5.0)
                        self._level = max(norm, self._level * 0.65)
                        self._last_packet_time = time.perf_counter()
                return (None, pyaudio.paContinue)

            self._stream = pa.open(
                format=pyaudio.paInt16,
                channels=channels,
                rate=rate,
                input=True,
                input_device_index=dev["index"],
                frames_per_buffer=1024,
                stream_callback=_cb,
            )
            self._pa = pa
            self._active = True
            self._level = 0.0
            self._last_packet_time = time.perf_counter()
            self._stream.start_stream()
            return True
        except Exception:  # noqa: BLE001
            with contextlib.suppress(OSError):
                pa.terminate()
            self._pa = None
            self._stream = None
            self._active = False
            return False

    def read_level(self) -> float:
        if not self._active:
            return 0.0
        dt = time.perf_counter() - self._last_packet_time
        if dt > 0.1:
            self._level *= max(0.0, 1.0 - dt * 4.5)
            if self._level < 0.01:
                self._level = 0.0
        return max(0.0, min(1.0, self._level))

    def stop(self) -> None:
        self._active = False
        self._level = 0.0
        if self._stream is not None:
            with contextlib.suppress(OSError):
                self._stream.stop_stream()
                self._stream.close()
            self._stream = None
        if self._pa is not None:
            with contextlib.suppress(OSError):
                self._pa.terminate()
            self._pa = None
