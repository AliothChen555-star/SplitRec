"""End-to-end integration test for FfmpegEngine (multi-region sync + audio mux + MP4 remux)."""

from __future__ import annotations

import json
import math
import shutil
import struct
import subprocess
import time
import wave
from pathlib import Path

import pytest

from splitrec.core.encoder_probe import EncoderCapability, ProbeReport
from splitrec.core.ffmpeg_cmd import AudioTrackSpec
from splitrec.core.models import MonitorInfo, QualityLevel, RecordingProfile, Region
from splitrec.engine.base import EngineState, RecordingProgress, SessionConfig
from splitrec.engine.ffmpeg_engine import FfmpegEngine, find_ffmpeg
from splitrec.platform.win.capture_source import SyntheticCaptureSourceBuilder


def _ffprobe_info(ffprobe: str, path: Path) -> dict:
    p = subprocess.run(
        [
            ffprobe,
            "-v",
            "error",
            "-count_frames",
            "-show_entries",
            "stream=codec_type,codec_name,width,height,nb_read_frames:format=duration",
            "-of",
            "json",
            str(path),
        ],
        capture_output=True,
        check=True,
    )
    return json.loads(p.stdout)


def _write_test_wav(path: Path, seconds: float = 2.5, rate: int = 48000) -> Path:
    n_frames = int(seconds * rate)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(rate)
        frames = bytearray()
        for i in range(n_frames):
            sample = int(8000 * math.sin(2 * math.pi * 440.0 * i / rate))
            frames += struct.pack("<hh", sample, sample)
        wf.writeframes(bytes(frames))
    return path


def _locate_tools() -> tuple[str, str]:
    try:
        ff = find_ffmpeg()
    except FileNotFoundError:
        pytest.skip("ffmpeg not available")
    fp = Path(ff).with_name("ffprobe.exe" if ff.lower().endswith(".exe") else "ffprobe")
    if not fp.exists():
        found = shutil.which("ffprobe")
        if not found:
            pytest.skip("ffprobe not available")
        fp = Path(found)
    return ff, str(fp)


def test_engine_records_three_regions_in_sync_with_audio_remux(tmp_path: Path):
    ff, fp = _locate_tools()
    states: list[EngineState] = []
    progress_events: list[RecordingProgress] = []

    # Use libx264 directly so the test is fast and deterministic even without GPU.
    fake_probe = ProbeReport(
        ffmpeg_version="integration",
        os_name="Windows",
        capabilities={"libx264": EncoderCapability("libx264", True, False, 0)},
    )
    engine = FfmpegEngine(
        ffmpeg_path=ff,
        source_builder=SyntheticCaptureSourceBuilder(duration_sec=2.0),
        probe_report=fake_probe,
        on_state=states.append,
        on_progress=progress_events.append,
    )

    regions = [
        Region(0, 0, 640, 360, name="左上", index=1),
        Region(640, 0, 480, 480, name="右上", index=2),
        Region(100, 400, 320, 240, name="左下", index=3),
    ]
    cfg = SessionConfig(
        monitor=MonitorInfo("mon0", "Test", 1280, 720, 1.0, 0),
        regions=regions,
        profile=RecordingProfile(
            level=QualityLevel.STANDARD,
            record_system_audio=False,  # we inject a deterministic WAV below
            container="mp4",
            create_session_subfolder=True,
        ),
        output_dir=tmp_path,
    )

    engine.start(cfg)
    assert engine.wait_until_recording(timeout=10.0)
    # Wait for the 2s synthetic stream to complete naturally, then stop/finalize.
    while engine._proc is not None and engine._proc.poll() is None:
        time.sleep(0.05)

    wav = _write_test_wav(tmp_path / "sys_audio.wav", seconds=2.0)
    outputs = engine.stop(override_audio_wav=wav)

    assert engine.state == EngineState.IDLE
    assert EngineState.PREPARING in states
    assert EngineState.RECORDING in states
    assert EngineState.FINALIZING in states
    assert len(progress_events) > 0
    assert len(outputs) == 3

    frame_counts = []
    expected_sizes = [(640, 360), (480, 480), (320, 240)]
    for out, (ew, eh) in zip(outputs, expected_sizes, strict=True):
        assert out.suffix == ".mp4"
        assert out.exists() and out.stat().st_size > 0
        info = _ffprobe_info(fp, out)
        streams = info["streams"]
        v = next(s for s in streams if s["codec_type"] == "video")
        a = next(s for s in streams if s["codec_type"] == "audio")
        assert (v["width"], v["height"]) == (ew, eh)
        assert v["codec_name"] == "h264"
        assert a["codec_name"] == "aac"
        frame_counts.append(int(v["nb_read_frames"]))

    assert len(set(frame_counts)) == 1, f"Frame mismatch across regions: {frame_counts}"
    assert frame_counts[0] == 60  # 2.0s * 30fps

    # Temp MKVs and WAV must be cleaned up after verified MP4 remux.
    assert list(tmp_path.rglob("*.mkv")) == []
    assert not wav.exists()


def test_engine_records_simultaneously_across_two_monitors(tmp_path: Path):
    ff, fp = _locate_tools()
    fake_probe = ProbeReport(
        ffmpeg_version="integration",
        os_name="Windows",
        capabilities={"libx264": EncoderCapability("libx264", True, False, 0)},
    )
    engine = FfmpegEngine(
        ffmpeg_path=ff,
        source_builder=SyntheticCaptureSourceBuilder(duration_sec=1.5),
        probe_report=fake_probe,
    )
    mon0 = MonitorInfo("mon0", "显示器 1", 1280, 720, 1.0, 0)
    mon1 = MonitorInfo("mon1", "显示器 2", 1600, 900, 1.0, 1)
    regions = [
        Region(0, 0, 640, 360, name="屏1左", index=1, monitor_id="mon0"),
        Region(640, 0, 640, 360, name="屏1右", index=2, monitor_id="mon0"),
        Region(100, 100, 800, 600, name="屏2主", index=3, monitor_id="mon1"),
    ]
    cfg = SessionConfig(
        monitor=mon0,
        monitors={"mon0": mon0, "mon1": mon1},
        regions=regions,
        profile=RecordingProfile(
            level=QualityLevel.STANDARD,
            record_system_audio=False,
            container="mp4",
        ),
        output_dir=tmp_path,
    )
    engine.start(cfg)
    assert engine.wait_until_recording(timeout=10.0)
    while engine._proc is not None and engine._proc.poll() is None:
        time.sleep(0.05)

    outputs = engine.stop()
    assert len(outputs) == 3
    expected = [(640, 360), (640, 360), (800, 600)]
    counts = []
    for out, (ew, eh) in zip(outputs, expected, strict=True):
        info = _ffprobe_info(fp, out)
        v = next(s for s in info["streams"] if s["codec_type"] == "video")
        assert (v["width"], v["height"]) == (ew, eh)
        counts.append(int(v["nb_read_frames"]))
    assert len(set(counts)) == 1 and counts[0] == 45


@pytest.mark.parametrize(("mode", "expected_audio_streams"), [("mixed", 1), ("separate", 2)])
def test_engine_dual_audio_mixed_and_separate_modes(
    tmp_path: Path, mode: str, expected_audio_streams: int
):
    ff, fp = _locate_tools()
    fake_probe = ProbeReport(
        ffmpeg_version="integration",
        os_name="Windows",
        capabilities={"libx264": EncoderCapability("libx264", True, False, 0)},
    )
    engine = FfmpegEngine(
        ffmpeg_path=ff,
        source_builder=SyntheticCaptureSourceBuilder(duration_sec=1.0),
        probe_report=fake_probe,
    )
    cfg = SessionConfig(
        monitor=MonitorInfo("mon0", "显示器 1", 1280, 720, 1.0, 0),
        regions=[
            Region(0, 0, 640, 360, name="A", index=1),
            Region(640, 0, 640, 360, name="B", index=2),
        ],
        profile=RecordingProfile(
            level=QualityLevel.STANDARD,
            record_system_audio=False,
            record_mic_audio=False,
            audio_track_mode=mode,
            container="mp4",
        ),
        output_dir=tmp_path,
    )
    engine.start(cfg)
    assert engine.wait_until_recording(timeout=10.0)
    while engine._proc is not None and engine._proc.poll() is None:
        time.sleep(0.05)

    sys_wav = _write_test_wav(tmp_path / "sys.wav", seconds=1.0)
    mic_wav = _write_test_wav(tmp_path / "mic.wav", seconds=1.0)
    outputs = engine.stop(
        override_audio_tracks=[
            AudioTrackSpec(sys_wav, "System Audio", volume_percent=85, offset_sec=0.0),
            AudioTrackSpec(mic_wav, "Microphone", volume_percent=125, offset_sec=0.02),
        ]
    )
    assert len(outputs) == 2
    for out in outputs:
        info = _ffprobe_info(fp, out)
        a_streams = [s for s in info["streams"] if s["codec_type"] == "audio"]
        assert len(a_streams) == expected_audio_streams
        assert all(s["codec_name"] == "aac" for s in a_streams)
