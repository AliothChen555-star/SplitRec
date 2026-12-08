"""Unit tests for FFmpeg command builder and encoder assignment."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pytest

from splitrec.core.encoder_probe import (
    EncoderCapability,
    ProbeReport,
    assign_encoders_for_regions,
)
from splitrec.core.ffmpeg_cmd import (
    AudioTrackSpec,
    LiveAudioInputSpec,
    MuxAudioInput,
    build_audio_encode_command,
    build_audio_mix_command,
    build_recording_command,
    build_remux_command,
    deduplicate_output_stems,
    format_output_stem,
    sanitize_filename,
)
from splitrec.core.models import MonitorInfo, QualityLevel, RecordingProfile, Region
from splitrec.platform.base import CaptureInputSpec
from splitrec.platform.win.capture_source import WinCaptureSourceBuilder


def _ddagrab_spec() -> CaptureInputSpec:
    return CaptureInputSpec(
        pre_input_args=[],
        filter_head="ddagrab=output_idx=0:framerate=30:draw_mouse=1,hwdownload,format=bgra",
    )


def test_single_region_avoids_redundant_split():
    argv = build_recording_command(
        ffmpeg_path="ffmpeg",
        capture_spec=_ddagrab_spec(),
        regions=[Region(0, 0, 1280, 720, name="主画面")],
        profile=RecordingProfile(),
        encoders=["h264_nvenc"],
        output_paths=[Path("out/r1.mkv")],
    )
    fc = argv[argv.index("-filter_complex") + 1]
    assert "split=" not in fc
    assert "crop=1280:720:0:0,format=nv12[v0]" in fc
    assert "-progress" in argv and "pipe:1" in argv
    assert argv[-1] == str(Path("out/r1.mkv"))


@pytest.mark.parametrize("count", [2, 4, 8])
def test_multi_region_builds_split_and_maps_each_output(count: int):
    regions = [Region(i * 100, 0, 320, 240, index=i + 1) for i in range(count)]
    encoders = ["h264_nvenc"] * count
    outputs = [Path(f"out/r{i}.mkv") for i in range(count)]
    argv = build_recording_command(
        ffmpeg_path="ffmpeg",
        capture_spec=_ddagrab_spec(),
        regions=regions,
        profile=RecordingProfile(level=QualityLevel.HIGH, output_scale_percent=75),
        encoders=encoders,
        output_paths=outputs,
    )
    fc = argv[argv.index("-filter_complex") + 1]
    assert f"split={count}" in fc
    assert "scale=trunc(iw*75/200)*2:trunc(ih*75/200)*2" in fc
    for i in range(count):
        assert f"[v{i}]" in argv
        assert str(outputs[i]) in argv


def test_live_audio_adds_aresample_and_asplit():
    regions = [Region(0, 0, 640, 360, index=1), Region(640, 0, 640, 360, index=2)]
    audio = LiveAudioInputSpec(
        input_args=["-f", "f32le", "-ar", "48000", "-ac", "2", "-i", r"\\.\pipe\splitrec_a"],
    )
    argv = build_recording_command(
        ffmpeg_path="ffmpeg",
        capture_spec=_ddagrab_spec(),
        regions=regions,
        profile=RecordingProfile(),
        encoders=["libx264", "libx264"],
        output_paths=[Path("a.mkv"), Path("b.mkv")],
        audio_input=audio,
    )
    fc = argv[argv.index("-filter_complex") + 1]
    assert "aresample=async=1000:first_pts=0,asplit=2[a0][a1]" in fc
    assert argv.count("-c:a") == 2


def test_odd_region_rejected():
    with pytest.raises(ValueError, match="odd"):
        build_recording_command(
            ffmpeg_path="ffmpeg",
            capture_spec=_ddagrab_spec(),
            regions=[Region(0, 0, 641, 360)],
            profile=RecordingProfile(),
            encoders=["libx264"],
            output_paths=[Path("a.mkv")],
        )


def test_encoder_assignment_overflows_past_nvenc_session_limit():
    report = ProbeReport(
        ffmpeg_version="test",
        os_name="Windows",
        capabilities={
            "h264_nvenc": EncoderCapability("h264_nvenc", True, True, max_concurrent=3),
            "h264_qsv": EncoderCapability("h264_qsv", True, True, max_concurrent=2),
            "libx264": EncoderCapability("libx264", True, False, max_concurrent=0),
        },
    )
    assigned = assign_encoders_for_regions(6, RecordingProfile(), report, os_name="Windows")
    assert assigned == [
        "h264_nvenc",
        "h264_nvenc",
        "h264_nvenc",
        "h264_qsv",
        "h264_qsv",
        "libx264",
    ]


def test_encoder_assignment_works_on_lgpl_build_without_x264():
    report = ProbeReport(
        ffmpeg_version="lgpl",
        os_name="Windows",
        capabilities={
            "h264_nvenc": EncoderCapability("h264_nvenc", False, True, 0, "no gpu"),
            "libx264": EncoderCapability("libx264", False, False, 0, "not compiled"),
            "libopenh264": EncoderCapability("libopenh264", True, False, 0),
        },
    )
    assigned = assign_encoders_for_regions(2, RecordingProfile(), report, os_name="Windows")
    assert assigned == ["libopenh264", "libopenh264"]


def test_filename_sanitization_and_remux_commands():
    assert sanitize_filename('a:b/c*?"<>|') == "a_b_c_"
    stem = format_output_stem(
        "{date}_{time}_{name}",
        Region(0, 0, 640, 360, name="左屏:1", index=1),
        now=datetime(2026, 12, 3, 21, 15, 0),
    )
    assert stem == "2026-12-03_21-15-00_左屏_1"

    enc_cmd = build_audio_encode_command("ffmpeg", Path("a.wav"), Path("a.m4a"))
    assert "-c:a" in enc_cmd and "aac" in enc_cmd

    remux = build_remux_command(
        "ffmpeg",
        Path("r1.mkv"),
        Path("r1.mp4"),
        audio_m4a_path=Path("a.m4a"),
        audio_offset_sec=0.12,
    )
    assert "-itsoffset" in remux and "0.120" in remux
    assert "-movflags" in remux and "+faststart" in remux
    assert "-c" in remux and "copy" in remux


def test_multi_monitor_builds_one_filter_graph_with_two_ddagrabs():
    specs = {
        "mon0": CaptureInputSpec(
            pre_input_args=[],
            filter_head="ddagrab=output_idx=0:framerate=30:draw_mouse=1,hwdownload,format=bgra",
        ),
        "mon1": CaptureInputSpec(
            pre_input_args=[],
            filter_head="ddagrab=output_idx=1:framerate=30:draw_mouse=1,hwdownload,format=bgra",
        ),
    }
    regions = [
        Region(0, 0, 960, 1080, name="屏1左", index=1, monitor_id="mon0"),
        Region(960, 0, 960, 1080, name="屏1右", index=2, monitor_id="mon0"),
        Region(0, 0, 1280, 720, name="屏2主", index=3, monitor_id="mon1"),
    ]
    argv = build_recording_command(
        ffmpeg_path="ffmpeg",
        capture_spec=specs,
        regions=regions,
        profile=RecordingProfile(),
        encoders=["h264_nvenc", "h264_nvenc", "h264_nvenc"],
        output_paths=[Path("r1.mkv"), Path("r2.mkv"), Path("r3.mkv")],
    )
    fc = argv[argv.index("-filter_complex") + 1]
    assert "ddagrab=output_idx=0" in fc
    assert "ddagrab=output_idx=1" in fc
    assert "split=2[m0_s0][m0_s1]" in fc
    assert "[v0]" in argv and "[v1]" in argv and "[v2]" in argv


def test_audio_volume_mix_and_separate_remux_commands():
    enc = build_audio_encode_command(
        "ffmpeg", Path("sys.wav"), Path("sys.m4a"), volume_percent=150
    )
    assert "-af" in enc
    af = enc[enc.index("-af") + 1]
    assert "volume=1.50" in af and "alimiter" in af

    mix = build_audio_mix_command(
        "ffmpeg",
        [
            AudioTrackSpec(Path("sys.wav"), "System Audio", volume_percent=80, offset_sec=0.0),
            AudioTrackSpec(Path("mic.wav"), "Microphone", volume_percent=130, offset_sec=0.05),
        ],
        Path("mixed.m4a"),
    )
    fc = mix[mix.index("-filter_complex") + 1]
    assert "volume=0.80" in fc
    assert "adelay=50:all=1,volume=1.30" in fc
    assert "amix=inputs=2" in fc

    sep = build_remux_command(
        "ffmpeg",
        Path("r1.mkv"),
        Path("r1.mp4"),
        audio_tracks=[
            MuxAudioInput(Path("sys.m4a"), title="System Audio", offset_sec=0.0),
            MuxAudioInput(Path("mic.m4a"), title="Microphone", offset_sec=0.02),
        ],
    )
    assert sep.count("-map") == 3
    assert "-shortest" not in sep
    assert "title=System Audio" in sep and "handler_name=System Audio" in sep
    assert "title=Microphone" in sep and "handler_name=Microphone" in sep


def test_deduplicate_output_stems_prevents_cross_monitor_collision():
    stems = deduplicate_output_stems(["2026-12-08_区域1", "2026-12-08_区域1", "2026-12-08_区域1"])
    assert stems == ["2026-12-08_区域1", "2026-12-08_区域1_2", "2026-12-08_区域1_3"]


def test_encoder_assignment_raises_when_all_capped_encoders_exhausted():
    report = ProbeReport(
        ffmpeg_version="capped",
        os_name="Windows",
        capabilities={
            "h264_nvenc": EncoderCapability("h264_nvenc", True, True, max_concurrent=2),
        },
    )
    with pytest.raises(RuntimeError, match="并发上限不足"):
        assign_encoders_for_regions(3, RecordingProfile(), report, os_name="Windows")


def test_gdigrab_multi_monitor_uses_distinct_virtual_desktop_offsets():
    builder = WinCaptureSourceBuilder("gdigrab")
    mon0 = MonitorInfo("m0", "屏1", 1920, 1080, 1.0, 0, phys_x=0, phys_y=0)
    mon1 = MonitorInfo("m1", "屏2", 2560, 1440, 1.5, 1, phys_x=1920, phys_y=0)
    s0 = builder.build_capture(mon0, 30, True)
    s1 = builder.build_capture(mon1, 30, True)
    assert "-offset_x" in s0.pre_input_args
    assert s0.pre_input_args[s0.pre_input_args.index("-offset_x") + 1] == "0"
    assert "-offset_x" in s1.pre_input_args
    assert s1.pre_input_args[s1.pre_input_args.index("-offset_x") + 1] == "1920"
    assert "2560x1440" in s1.pre_input_args


def test_deduplicate_output_stems_avoids_existing_files():
    stems = deduplicate_output_stems(
        ["clip", "clip"],
        existing_stems={"clip", "clip_2"},
    )
    assert stems == ["clip_3", "clip_4"]


def test_cli_load_layout_preserves_phys_offsets_for_gdigrab(tmp_path: Path):
    import json

    from splitrec.__main__ import _load_layout

    cfg_file = tmp_path / "layout.json"
    cfg_file.write_text(
        json.dumps(
            {
                "monitor": {
                    "id": "mon_left",
                    "name": "Left",
                    "width": 1920,
                    "height": 1080,
                    "dpr": 1.0,
                    "capture_index": 1,
                    "phys_x": -640,
                    "phys_y": 140,
                },
                "regions": [{"x": 0, "y": 0, "w": 640, "h": 360, "name": "A"}],
                "profile": {"capture_backend": "gdigrab"},
            }
        ),
        encoding="utf-8",
    )
    mon, regions, profile, _out_dir = _load_layout(cfg_file)
    assert (mon.phys_x, mon.phys_y) == (-640, 140)
    assert regions[0].monitor_id == "mon_left"
    spec = WinCaptureSourceBuilder(profile.capture_backend).build_capture(mon, 30, True)
    assert spec.pre_input_args[spec.pre_input_args.index("-offset_x") + 1] == "-640"
    assert spec.pre_input_args[spec.pre_input_args.index("-offset_y") + 1] == "140"


def test_audio_encode_and_mix_handle_positive_and_negative_offsets_with_target_duration():
    enc_pos = build_audio_encode_command(
        "ffmpeg",
        Path("a.wav"),
        Path("a.m4a"),
        delay_start_sec=0.25,
        target_duration_sec=2.0,
    )
    assert "-af" in enc_pos
    assert "adelay=250:all=1,apad" in enc_pos[enc_pos.index("-af") + 1]
    assert enc_pos[enc_pos.index("-t") + 1] == "2.000"

    enc_neg = build_audio_encode_command(
        "ffmpeg",
        Path("a.wav"),
        Path("a.m4a"),
        trim_start_sec=0.3,
        target_duration_sec=1.5,
    )
    assert enc_neg[enc_neg.index("-ss") + 1] == "0.300"
    assert enc_neg[enc_neg.index("-t") + 1] == "1.500"

    mix = build_audio_mix_command(
        "ffmpeg",
        [
            AudioTrackSpec(Path("sys.wav"), "System Audio", volume_percent=100, offset_sec=-0.2),
            AudioTrackSpec(Path("mic.wav"), "Microphone", volume_percent=90, offset_sec=0.15),
        ],
        Path("mix.m4a"),
        target_duration_sec=2.0,
    )
    assert mix[mix.index("-ss") + 1] == "0.200"
    fc = mix[mix.index("-filter_complex") + 1]
    assert "adelay=150:all=1,volume=0.90" in fc
    assert ",apad[aout]" in fc
    assert mix[mix.index("-t") + 1] == "2.000"
