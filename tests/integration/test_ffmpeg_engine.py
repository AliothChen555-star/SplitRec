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
            "stream=codec_type,codec_name,width,height,nb_read_frames,duration"
            ":stream_tags=handler_name,title:format=duration",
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
        if mode == "separate":
            handlers = [s.get("tags", {}).get("handler_name") for s in a_streams]
            assert handlers == ["System Audio", "Microphone"]


def test_cross_monitor_duplicate_default_region_names_both_saved(tmp_path: Path):
    """Regression P1-1: two monitors both having a region named '区域1' must produce 2 MP4s."""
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
    mon0 = MonitorInfo("mon0", "屏1", 1280, 720, 1.0, 0)
    mon1 = MonitorInfo("mon1", "屏2", 1600, 900, 1.0, 1)
    cfg = SessionConfig(
        monitor=mon0,
        monitors={"mon0": mon0, "mon1": mon1},
        regions=[
            Region(0, 0, 640, 360, name="区域1", index=1, monitor_id="mon0"),
            Region(0, 0, 800, 480, name="区域1", index=2, monitor_id="mon1"),
        ],
        profile=RecordingProfile(record_system_audio=False, container="mp4"),
        output_dir=tmp_path,
    )
    engine.start(cfg)
    assert engine.wait_until_recording(timeout=10.0)
    while engine._proc is not None and engine._proc.poll() is None:
        time.sleep(0.05)
    outputs = engine.stop()
    assert len(outputs) == 2
    assert len({p.name.lower() for p in outputs}) == 2
    sizes = []
    for p in outputs:
        info = _ffprobe_info(fp, p)
        v = next(s for s in info["streams"] if s["codec_type"] == "video")
        sizes.append((v["width"], v["height"]))
    assert sizes == [(640, 360), (800, 480)]


def test_real_stop_path_collects_both_system_and_mic_recorders(tmp_path: Path):
    """Regression P1-2: normal stop() path must collect BOTH _audio_recorder and _mic_recorder."""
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
        monitor=MonitorInfo("mon0", "屏1", 1280, 720, 1.0, 0),
        regions=[Region(0, 0, 640, 360, name="主画面", index=1)],
        profile=RecordingProfile(
            record_system_audio=False,
            record_mic_audio=False,
            audio_track_mode="separate",
            container="mp4",
        ),
        output_dir=tmp_path,
    )
    engine.start(cfg)
    assert engine.wait_until_recording(timeout=10.0)
    while engine._proc is not None and engine._proc.poll() is None:
        time.sleep(0.05)

    sys_wav = _write_test_wav(tmp_path / "_sys.wav", seconds=1.0)
    mic_wav = _write_test_wav(tmp_path / "_mic.wav", seconds=1.0)

    class _MockRec:
        def __init__(self, path: Path, t0: float) -> None:
            self._path = path
            self.t_audio0 = t0

        def stop(self) -> Path:
            return self._path

    t0 = engine._t_video0 or time.perf_counter()
    engine._audio_recorder = _MockRec(sys_wav, t0)  # type: ignore[assignment]
    engine._mic_recorder = _MockRec(mic_wav, t0)  # type: ignore[assignment]

    outputs = engine.stop()
    assert len(outputs) == 1
    info = _ffprobe_info(fp, outputs[0])
    a_streams = [s for s in info["streams"] if s["codec_type"] == "audio"]
    assert len(a_streams) == 2
    assert [s.get("tags", {}).get("handler_name") for s in a_streams] == [
        "System Audio",
        "Microphone",
    ]
    assert not sys_wav.exists() and not mic_wav.exists()


def test_short_audio_track_does_not_truncate_video_frames(tmp_path: Path):
    """Regression P1-3: a 0.5s audio track must NEVER truncate a 60-frame (2.0s) video."""
    ff, fp = _locate_tools()
    fake_probe = ProbeReport(
        ffmpeg_version="integration",
        os_name="Windows",
        capabilities={"libx264": EncoderCapability("libx264", True, False, 0)},
    )
    engine = FfmpegEngine(
        ffmpeg_path=ff,
        source_builder=SyntheticCaptureSourceBuilder(duration_sec=2.0),
        probe_report=fake_probe,
    )
    cfg = SessionConfig(
        monitor=MonitorInfo("mon0", "屏1", 1280, 720, 1.0, 0),
        regions=[Region(0, 0, 640, 360, name="完整视频", index=1)],
        profile=RecordingProfile(
            record_system_audio=False,
            audio_track_mode="separate",
            container="mp4",
        ),
        output_dir=tmp_path,
    )
    engine.start(cfg)
    assert engine.wait_until_recording(timeout=10.0)
    while engine._proc is not None and engine._proc.poll() is None:
        time.sleep(0.05)

    short_wav = _write_test_wav(tmp_path / "short.wav", seconds=0.5)
    full_wav = _write_test_wav(tmp_path / "full.wav", seconds=2.0)
    outputs = engine.stop(
        override_audio_tracks=[
            AudioTrackSpec(short_wav, "System Audio", volume_percent=100),
            AudioTrackSpec(full_wav, "Microphone", volume_percent=100),
        ]
    )
    assert len(outputs) == 1
    info = _ffprobe_info(fp, outputs[0])
    v = next(s for s in info["streams"] if s["codec_type"] == "video")
    assert int(v["nb_read_frames"]) == 60


def test_stop_during_preparing_cancels_start_without_launching_ffmpeg(tmp_path: Path):
    """Regression P1-4: calling stop() while encoder probe runs must prevent FFmpeg launch."""
    import threading

    ff, _fp = _locate_tools()
    probe_started = threading.Event()
    release_probe = threading.Event()

    class _SlowEngine(FfmpegEngine):
        def _ensure_probe(self, config: SessionConfig) -> ProbeReport:
            probe_started.set()
            release_probe.wait(timeout=5.0)
            return ProbeReport(
                ffmpeg_version="slow",
                os_name="Windows",
                capabilities={"libx264": EncoderCapability("libx264", True, False, 0)},
            )

    engine = _SlowEngine(
        ffmpeg_path=ff,
        source_builder=SyntheticCaptureSourceBuilder(duration_sec=2.0),
    )
    cfg = SessionConfig(
        monitor=MonitorInfo("mon0", "屏1", 1280, 720, 1.0, 0),
        regions=[Region(0, 0, 640, 360, name="A", index=1)],
        profile=RecordingProfile(record_system_audio=False, container="mp4"),
        output_dir=tmp_path,
    )
    t_start = threading.Thread(target=engine.start, args=(cfg,))
    t_start.start()
    assert probe_started.wait(timeout=3.0)

    stop_result: list[list[Path]] = []
    t_stop = threading.Thread(target=lambda: stop_result.append(engine.stop()))
    t_stop.start()
    time.sleep(0.1)
    release_probe.set()

    t_start.join(timeout=5.0)
    t_stop.join(timeout=5.0)
    assert stop_result == [[]]
    assert engine.state == EngineState.IDLE
    assert engine._proc is None
    assert list(tmp_path.rglob("*.mp4")) == []
    assert list(tmp_path.rglob("*.mkv")) == []


def test_unexpected_ffmpeg_exit_triggers_error_state_and_callback(tmp_path: Path):
    """Regression P2-1: FFmpeg non-zero exit during PREPARING must emit ERROR + on_error."""
    import threading

    from splitrec.platform.base import CaptureInputSpec

    ff, _fp = _locate_tools()
    errors: list[str] = []
    err_event = threading.Event()

    def _on_err(msg: str) -> None:
        errors.append(msg)
        err_event.set()

    class _BrokenSource:
        def build_capture(
            self, monitor: MonitorInfo, fps: int, draw_mouse: bool
        ) -> CaptureInputSpec:
            return CaptureInputSpec(
                pre_input_args=[],
                filter_head="nonexistent_filter_xyz_123",
            )

    fake_probe = ProbeReport(
        ffmpeg_version="integration",
        os_name="Windows",
        capabilities={"libx264": EncoderCapability("libx264", True, False, 0)},
    )
    engine = FfmpegEngine(
        ffmpeg_path=ff,
        source_builder=_BrokenSource(),
        probe_report=fake_probe,
        on_error=_on_err,
    )
    cfg = SessionConfig(
        monitor=MonitorInfo("mon0", "屏1", 1280, 720, 1.0, 0),
        regions=[Region(0, 0, 640, 360, name="A", index=1)],
        profile=RecordingProfile(record_system_audio=False, container="mp4"),
        output_dir=tmp_path,
    )
    engine.start(cfg)
    assert err_event.wait(timeout=10.0), "on_error callback was not triggered!"
    assert engine.state == EngineState.ERROR
    assert len(errors) == 1 and errors[0]


def test_mkv_audio_mux_does_not_overwrite_clip_muxed_region(tmp_path: Path):
    """Regression P1-1a: regions named 'clip' and 'clip_muxed' in MKV+audio mode both survive."""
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
        monitor=MonitorInfo("mon0", "屏1", 1280, 720, 1.0, 0),
        regions=[
            Region(0, 0, 320, 240, name="clip", index=1),
            Region(320, 0, 640, 360, name="clip_muxed", index=2),
        ],
        profile=RecordingProfile(
            record_system_audio=False,
            container="mkv",
            filename_template="{name}",
            create_session_subfolder=True,
        ),
        output_dir=tmp_path,
    )
    engine.start(cfg)
    assert engine.wait_until_recording(timeout=10.0)
    while engine._proc is not None and engine._proc.poll() is None:
        time.sleep(0.05)

    wav = _write_test_wav(tmp_path / "sys.wav", seconds=1.0)
    outputs = engine.stop(override_audio_wav=wav)
    assert [p.name for p in outputs] == ["clip.mkv", "clip_muxed.mkv"]
    sizes = []
    for p in outputs:
        assert p.exists() and p.stat().st_size > 0
        info = _ffprobe_info(fp, p)
        v = next(s for s in info["streams"] if s["codec_type"] == "video")
        a = [s for s in info["streams"] if s["codec_type"] == "audio"]
        assert len(a) == 1
        sizes.append((v["width"], v["height"]))
    assert sizes == [(320, 240), (640, 360)]


def test_no_subfolder_same_template_does_not_overwrite_existing_mp4(tmp_path: Path):
    """Regression P1-1b: create_session_subfolder=False + {name} must not overwrite prior MP4."""
    ff, fp = _locate_tools()
    fake_probe = ProbeReport(
        ffmpeg_version="integration",
        os_name="Windows",
        capabilities={"libx264": EncoderCapability("libx264", True, False, 0)},
    )
    profile = RecordingProfile(
        record_system_audio=False,
        container="mp4",
        filename_template="{name}",
        create_session_subfolder=False,
    )

    def _record_once(width: int, height: int) -> list[Path]:
        eng = FfmpegEngine(
            ffmpeg_path=ff,
            source_builder=SyntheticCaptureSourceBuilder(duration_sec=1.0),
            probe_report=fake_probe,
        )
        cfg = SessionConfig(
            monitor=MonitorInfo("mon0", "屏1", 1280, 720, 1.0, 0),
            regions=[Region(0, 0, width, height, name="clip", index=1)],
            profile=profile,
            output_dir=tmp_path,
        )
        eng.start(cfg)
        assert eng.wait_until_recording(timeout=10.0)
        while eng._proc is not None and eng._proc.poll() is None:
            time.sleep(0.05)
        return eng.stop()

    first = _record_once(320, 240)
    second = _record_once(640, 360)
    assert first[0].name == "clip.mp4"
    assert second[0].name == "clip_2.mp4"
    v1 = next(s for s in _ffprobe_info(fp, first[0])["streams"] if s["codec_type"] == "video")
    v2 = next(s for s in _ffprobe_info(fp, second[0])["streams"] if s["codec_type"] == "video")
    assert (v1["width"], v1["height"]) == (320, 240)
    assert (v2["width"], v2["height"]) == (640, 360)


def test_pre_start_stop_cancels_armed_engine_without_launching_ffmpeg(tmp_path: Path):
    """Regression P1-2 (engine): stop() after arm() and before start() must abort start()."""
    ff, _fp = _locate_tools()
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
        monitor=MonitorInfo("mon0", "屏1", 1280, 720, 1.0, 0),
        regions=[Region(0, 0, 640, 360, name="A", index=1)],
        profile=RecordingProfile(record_system_audio=False, container="mp4"),
        output_dir=tmp_path,
    )
    engine.arm()
    assert engine.stop() == []
    # Now start() finally runs on the background thread -> must abort immediately!
    engine.start(cfg)
    assert engine.state == EngineState.IDLE
    assert engine._proc is None
    assert list(tmp_path.rglob("*.mp4")) == []
    assert list(tmp_path.rglob("*.mkv")) == []


def test_cli_record_returns_nonzero_when_ffmpeg_fails(tmp_path: Path, monkeypatch, capsys):
    """Regression P2-1 (CLI): broken capture source must return non-zero and print error."""
    import json

    from splitrec import __main__ as cli_mod
    from splitrec.platform.base import CaptureInputSpec

    ff, _fp = _locate_tools()
    cfg_file = tmp_path / "broken.json"
    cfg_file.write_text(
        json.dumps(
            {
                "monitor": {"id": "m0", "width": 1280, "height": 720},
                "regions": [{"x": 0, "y": 0, "w": 640, "h": 360, "name": "A"}],
                "profile": {
                    "record_system_audio": False,
                    "encoder": "libx264",
                    "capture_backend": "ddagrab",
                },
                "output_dir": str(tmp_path / "out"),
            }
        ),
        encoding="utf-8",
    )

    class _BrokenBuilder:
        def __init__(self, _backend: str = "ddagrab") -> None:
            pass

        def build_capture(
            self, monitor: MonitorInfo, fps: int, draw_mouse: bool
        ) -> CaptureInputSpec:
            return CaptureInputSpec(pre_input_args=[], filter_head="nonexistent_filter_xyz_999")

    monkeypatch.setattr(cli_mod, "WinCaptureSourceBuilder", _BrokenBuilder)
    rc = cli_mod.main(
        ["record", "--config", str(cfg_file), "--seconds", "1", "--quiet", "--ffmpeg", ff]
    )
    captured = capsys.readouterr()
    assert rc == 1
    assert captured.err.strip()
    assert list((tmp_path / "out").rglob("*.mp4")) == []


def test_long_audio_track_does_not_stretch_video_duration(tmp_path: Path):
    """Regression P2-3: 4.0s audio + 2.0s (60-frame) video must yield ~2.0s MP4, not 4.0s."""
    ff, fp = _locate_tools()
    fake_probe = ProbeReport(
        ffmpeg_version="integration",
        os_name="Windows",
        capabilities={"libx264": EncoderCapability("libx264", True, False, 0)},
    )
    for mode in ("mixed", "separate"):
        out_dir = tmp_path / mode
        engine = FfmpegEngine(
            ffmpeg_path=ff,
            source_builder=SyntheticCaptureSourceBuilder(duration_sec=2.0),
            probe_report=fake_probe,
        )
        cfg = SessionConfig(
            monitor=MonitorInfo("mon0", "屏1", 1280, 720, 1.0, 0),
            regions=[Region(0, 0, 640, 360, name="同步测试", index=1)],
            profile=RecordingProfile(
                record_system_audio=False,
                audio_track_mode=mode,
                container="mp4",
            ),
            output_dir=out_dir,
        )
        engine.start(cfg)
        assert engine.wait_until_recording(timeout=10.0)
        while engine._proc is not None and engine._proc.poll() is None:
            time.sleep(0.05)

        long_sys = _write_test_wav(tmp_path / f"long_sys_{mode}.wav", seconds=4.0)
        long_mic = _write_test_wav(tmp_path / f"long_mic_{mode}.wav", seconds=3.5)
        outputs = engine.stop(
            override_audio_tracks=[
                AudioTrackSpec(long_sys, "System Audio", volume_percent=100),
                AudioTrackSpec(long_mic, "Microphone", volume_percent=100),
            ]
        )
        assert len(outputs) == 1
        info = _ffprobe_info(fp, outputs[0])
        v = next(s for s in info["streams"] if s["codec_type"] == "video")
        a_streams = [s for s in info["streams"] if s["codec_type"] == "audio"]
        assert int(v["nb_read_frames"]) == 60
        fmt_dur = float(info["format"]["duration"])
        v_dur = float(v["duration"])
        assert abs(fmt_dur - v_dur) <= 0.05, f"{mode}: fmt_dur={fmt_dur} vs v_dur={v_dur}"
        assert fmt_dur < 2.1, f"{mode}: audio stretched MP4 to {fmt_dur}s!"
        for a in a_streams:
            a_dur = float(a["duration"])
            assert abs(a_dur - v_dur) <= 0.05, f"{mode}: a_dur={a_dur} vs v_dur={v_dur}"


def _make_synthetic_mkv(ffmpeg: str, out_path: Path, duration_sec: float, size: str = "320x240"):
    subprocess.run(
        [
            ffmpeg,
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            f"testsrc2=size={size}:rate=30:duration={duration_sec}",
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-pix_fmt",
            "yuv420p",
            str(out_path),
        ],
        check=True,
        capture_output=True,
    )


def test_publish_permission_error_preserves_source_mkv_temp_output_and_wav(
    tmp_path: Path, monkeypatch
):
    """Regression P1 (safe publish): PermissionError on publish keeps MKV, verified temp, & WAV."""
    from splitrec.engine import postprocess as pp_mod

    ff, fp = _locate_tools()
    src_mkv = tmp_path / "._splitrec_tmp_abc_0.mkv"
    final_mp4 = tmp_path / "clip.mp4"
    _make_synthetic_mkv(ff, src_mkv, duration_sec=2.0)
    wav = _write_test_wav(tmp_path / "audio.wav", seconds=2.0)

    def _deny_rename(_src, _dst):
        raise PermissionError("Access denied while publishing final MP4")

    monkeypatch.setattr(pp_mod.os, "rename", _deny_rename)

    with pytest.raises(RuntimeError) as exc_info:
        pp_mod.finalize_session(
            ffmpeg_path=ff,
            mkv_paths=[src_mkv],
            final_paths=[final_mp4],
            target_container="mp4",
            audio_tracks=[AudioTrackSpec(wav, "System Audio")],
        )

    msg = str(exc_info.value)
    remux_temps = list(tmp_path.glob("._splitrec_remux_*.mp4"))
    assert len(remux_temps) == 1, "Completed temp remux file should be preserved on publish error!"
    assert src_mkv.exists(), "Source MKV was deleted before publish succeeded!"
    assert wav.exists(), "Source WAV was deleted on publish failure!"
    assert not final_mp4.exists()
    assert str(src_mkv) in msg
    assert str(remux_temps[0]) in msg
    assert str(wav) in msg

    # Verify preserved source MKV and verified temp remux are both readable with all 60 frames.
    mkv_info = _ffprobe_info(fp, src_mkv)
    v_mkv = next(s for s in mkv_info["streams"] if s["codec_type"] == "video")
    assert int(v_mkv["nb_read_frames"]) == 60

    tmp_info = _ffprobe_info(fp, remux_temps[0])
    v_tmp = next(s for s in tmp_info["streams"] if s["codec_type"] == "video")
    a_tmp = [s for s in tmp_info["streams"] if s["codec_type"] == "audio"]
    assert int(v_tmp["nb_read_frames"]) == 60
    assert len(a_tmp) == 1


def test_concurrent_sessions_same_name_both_preserved_on_publish(tmp_path: Path):
    """Regression P1 (concurrent rename): two sessions pick same path, then stop sequentially."""
    ff, fp = _locate_tools()
    fake_probe = ProbeReport(
        ffmpeg_version="integration",
        os_name="Windows",
        capabilities={"libx264": EncoderCapability("libx264", True, False, 0)},
    )
    profile = RecordingProfile(
        record_system_audio=False,
        container="mp4",
        filename_template="{name}",
        create_session_subfolder=False,
    )
    eng1 = FfmpegEngine(
        ffmpeg_path=ff,
        source_builder=SyntheticCaptureSourceBuilder(duration_sec=1.0),
        probe_report=fake_probe,
    )
    eng2 = FfmpegEngine(
        ffmpeg_path=ff,
        source_builder=SyntheticCaptureSourceBuilder(duration_sec=1.0),
        probe_report=fake_probe,
    )
    cfg1 = SessionConfig(
        monitor=MonitorInfo("mon0", "屏1", 1280, 720, 1.0, 0),
        regions=[Region(0, 0, 320, 240, name="clip", index=1)],
        profile=profile,
        output_dir=tmp_path,
    )
    cfg2 = SessionConfig(
        monitor=MonitorInfo("mon0", "屏1", 1280, 720, 1.0, 0),
        regions=[Region(0, 0, 640, 360, name="clip", index=1)],
        profile=profile,
        output_dir=tmp_path,
    )

    # Start BOTH sessions before either finishes so both choose tmp_path / "clip.mp4".
    eng1.start(cfg1)
    eng2.start(cfg2)
    assert eng1._final_paths == [tmp_path / "clip.mp4"]
    assert eng2._final_paths == [tmp_path / "clip.mp4"]
    assert eng1.wait_until_recording(timeout=10.0)
    assert eng2.wait_until_recording(timeout=10.0)

    while eng1._proc is not None and eng1._proc.poll() is None:
        time.sleep(0.05)
    while eng2._proc is not None and eng2._proc.poll() is None:
        time.sleep(0.05)

    out1 = eng1.stop()
    out2 = eng2.stop()
    assert out1 == [tmp_path / "clip.mp4"]
    assert out2 == [tmp_path / "clip_2.mp4"]

    v1 = next(s for s in _ffprobe_info(fp, out1[0])["streams"] if s["codec_type"] == "video")
    v2 = next(s for s in _ffprobe_info(fp, out2[0])["streams"] if s["codec_type"] == "video")
    assert (v1["width"], v1["height"]) == (320, 240)
    assert (v2["width"], v2["height"]) == (640, 360)


def test_per_region_duration_sync_without_ffprobe_and_aac_reuse(tmp_path: Path, monkeypatch):
    """Regression P2: missing ffprobe falls back to ffmpeg; 2s & 1s regions match own durations."""
    from splitrec.engine import postprocess as pp_mod

    ff, fp = _locate_tools()
    mkv_2s = tmp_path / "._tmp_2s.mkv"
    mkv_1s = tmp_path / "._tmp_1s.mkv"
    mkv_1s_b = tmp_path / "._tmp_1s_b.mkv"
    _make_synthetic_mkv(ff, mkv_2s, duration_sec=2.0, size="320x240")
    _make_synthetic_mkv(ff, mkv_1s, duration_sec=1.0, size="480x270")
    _make_synthetic_mkv(ff, mkv_1s_b, duration_sec=1.0, size="640x360")
    long_wav = _write_test_wav(tmp_path / "long_audio.wav", seconds=4.0)

    # Simulate missing ffprobe so ffmpeg null-decode fallback is exercised!
    monkeypatch.setattr(pp_mod, "_find_ffprobe", lambda _ff: None)

    encode_calls = 0
    orig_encode = pp_mod._encode_audio_for_duration

    def _counting_encode(*args, **kwargs):
        nonlocal encode_calls
        encode_calls += 1
        return orig_encode(*args, **kwargs)

    monkeypatch.setattr(pp_mod, "_encode_audio_for_duration", _counting_encode)

    out_2s = tmp_path / "region_2s.mp4"
    out_1s = tmp_path / "region_1s.mp4"
    out_1s_b = tmp_path / "region_1s_b.mp4"
    produced = pp_mod.finalize_session(
        ffmpeg_path=ff,
        mkv_paths=[mkv_2s, mkv_1s, mkv_1s_b],
        final_paths=[out_2s, out_1s, out_1s_b],
        target_container="mp4",
        audio_tracks=[AudioTrackSpec(long_wav, "System Audio", offset_sec=0.15)],
    )
    assert produced == [out_2s, out_1s, out_1s_b]
    # 2 unique durations (2.0s and 1.0s) -> AAC encoded only twice across 3 regions!
    assert encode_calls == 2

    info_2s = _ffprobe_info(fp, out_2s)
    v2 = next(s for s in info_2s["streams"] if s["codec_type"] == "video")
    a2 = next(s for s in info_2s["streams"] if s["codec_type"] == "audio")
    assert int(v2["nb_read_frames"]) == 60
    assert abs(float(info_2s["format"]["duration"]) - 2.0) <= 0.05
    assert abs(float(a2["duration"]) - 2.0) <= 0.05

    for out_p in (out_1s, out_1s_b):
        info_1s = _ffprobe_info(fp, out_p)
        v1 = next(s for s in info_1s["streams"] if s["codec_type"] == "video")
        a1 = next(s for s in info_1s["streams"] if s["codec_type"] == "audio")
        assert int(v1["nb_read_frames"]) == 30
        assert abs(float(info_1s["format"]["duration"]) - 1.0) <= 0.05
        assert abs(float(a1["duration"]) - 1.0) <= 0.05


def test_probe_failure_preserves_source_mkv_and_wav_with_details(tmp_path: Path, monkeypatch):
    """Regression P2: if both ffprobe and ffmpeg fallback fail, preserve MKV & WAV and report."""
    from splitrec.engine import postprocess as pp_mod

    ff, _fp = _locate_tools()
    src_mkv = tmp_path / "._tmp_src.mkv"
    _make_synthetic_mkv(ff, src_mkv, duration_sec=1.0)
    wav = _write_test_wav(tmp_path / "sys.wav", seconds=1.0)

    monkeypatch.setattr(pp_mod, "_find_ffprobe", lambda _ff: None)
    monkeypatch.setattr(
        pp_mod,
        "_probe_duration_ffmpeg",
        lambda _ff, _p: (None, "simulated ffmpeg probe failure"),
    )

    with pytest.raises(RuntimeError) as exc_info:
        pp_mod.finalize_session(
            ffmpeg_path=ff,
            mkv_paths=[src_mkv],
            final_paths=[tmp_path / "out.mp4"],
            target_container="mp4",
            audio_tracks=[AudioTrackSpec(wav, "System Audio")],
        )

    msg = str(exc_info.value)
    assert "ffprobe not found" in msg
    assert "simulated ffmpeg probe failure" in msg
    assert str(src_mkv) in msg
    assert str(wav) in msg
    assert src_mkv.exists() and wav.exists()
