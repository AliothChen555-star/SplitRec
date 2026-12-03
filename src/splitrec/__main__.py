"""CLI entry point for SplitRec (`python -m splitrec`)."""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

from splitrec import __version__
from splitrec.core.encoder_probe import probe_encoders
from splitrec.core.models import MonitorInfo, QualityLevel, RecordingProfile, Region
from splitrec.core.presets import effective_fps
from splitrec.engine.base import SessionConfig
from splitrec.engine.ffmpeg_engine import FfmpegEngine, find_ffmpeg
from splitrec.platform.win.capture_source import (
    SyntheticCaptureSourceBuilder,
    WinCaptureSourceBuilder,
)


def _cmd_probe(args: argparse.Namespace) -> int:
    ff = find_ffmpeg(args.ffmpeg)
    report = probe_encoders(
        ffmpeg_path=ff,
        size=args.size,
        max_concurrency=args.concurrency,
    )
    print(json.dumps(report.to_dict(), indent=2, ensure_ascii=False))
    return 0 if report.usable() else 1


def _load_layout(path: Path) -> tuple[MonitorInfo, list[Region], RecordingProfile, Path]:
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    mon_d = data.get("monitor", {})
    monitor = MonitorInfo(
        id=mon_d.get("id", "primary"),
        name=mon_d.get("name", "Monitor 1"),
        width=int(mon_d.get("width", 1920)),
        height=int(mon_d.get("height", 1080)),
        dpr=float(mon_d.get("dpr", 1.0)),
        capture_index=int(mon_d.get("capture_index", 0)),
    )
    regions = [
        Region(
            x=int(r["x"]),
            y=int(r["y"]),
            w=int(r["w"]),
            h=int(r["h"]),
            name=str(r.get("name", f"区域{i + 1}")),
            index=i + 1,
            enabled=bool(r.get("enabled", True)),
        )
        for i, r in enumerate(data["regions"])
    ]
    prof_d = data.get("profile", {})
    profile = RecordingProfile(
        level=QualityLevel(int(prof_d.get("level", 3))),
        encoder=str(prof_d.get("encoder", "auto")),
        codec=str(prof_d.get("codec", "h264")),
        fps=int(prof_d["fps"]) if prof_d.get("fps") is not None else None,
        rate_control=str(prof_d.get("rate_control", "cq")),
        quality_value=(
            int(prof_d["quality_value"]) if prof_d.get("quality_value") is not None else None
        ),
        bitrate_kbps=(
            int(prof_d["bitrate_kbps"]) if prof_d.get("bitrate_kbps") is not None else None
        ),
        capture_backend=str(prof_d.get("capture_backend", "ddagrab")),
        draw_mouse=bool(prof_d.get("draw_mouse", True)),
        record_system_audio=bool(prof_d.get("record_system_audio", True)),
        container=str(prof_d.get("container", "mp4")),
        create_session_subfolder=bool(prof_d.get("create_session_subfolder", True)),
    )
    out_dir = Path(data.get("output_dir", "./recordings"))
    return monitor, regions, profile, out_dir


def _cmd_record(args: argparse.Namespace) -> int:
    monitor, regions, profile, out_dir = _load_layout(Path(args.config))
    if args.output_dir:
        out_dir = Path(args.output_dir)
    if args.no_audio:
        profile.record_system_audio = False

    builder = (
        SyntheticCaptureSourceBuilder(duration_sec=args.seconds)
        if args.synthetic
        else WinCaptureSourceBuilder(profile.capture_backend)
    )
    engine = FfmpegEngine(
        ffmpeg_path=args.ffmpeg,
        source_builder=builder,
        on_progress=lambda p: (
            print(
                f"\rframe={p.frame} fps={p.fps:.1f} t={p.elapsed_seconds:.1f}s",
                end="",
                flush=True,
            )
            if not args.quiet
            else None
        ),
    )
    cfg = SessionConfig(monitor=monitor, regions=regions, profile=profile, output_dir=out_dir)
    fps = effective_fps(profile)
    max_frames = round(args.seconds * fps) if (args.synthetic and args.seconds) else None

    engine.start(cfg, max_frames=max_frames)
    try:
        if args.seconds:
            if not args.synthetic:
                engine.wait_until_recording(timeout=10.0)
                time.sleep(args.seconds)
            else:
                # Wait for bounded synthetic encode to finish naturally
                while engine._proc is not None and engine._proc.poll() is None:
                    time.sleep(0.05)
        else:
            print("Recording... press Ctrl+C to stop.")
            while True:
                time.sleep(0.2)
    except KeyboardInterrupt:
        pass

    outputs = engine.stop()
    if not args.quiet:
        print()
    for p in outputs:
        print(p)
    return 0


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="splitrec", description="SplitRec multi-region recorder")
    ap.add_argument("--version", action="store_true", help="Print version and exit")
    sub = ap.add_subparsers(dest="command")

    p_probe = sub.add_parser("probe", help="Probe usable FFmpeg video encoders")
    p_probe.add_argument("--ffmpeg", default=None)
    p_probe.add_argument("--size", default="640x360")
    p_probe.add_argument("--concurrency", type=int, default=8)
    p_probe.set_defaults(func=_cmd_probe)

    p_rec = sub.add_parser("record", help="Record regions defined in a JSON layout file")
    p_rec.add_argument("--config", required=True, help="Path to layout JSON file")
    p_rec.add_argument("--seconds", type=float, default=None, help="Auto-stop after N seconds")
    p_rec.add_argument("--output-dir", default=None, help="Override output directory")
    p_rec.add_argument("--ffmpeg", default=None, help="Explicit ffmpeg executable path")
    p_rec.add_argument("--synthetic", action="store_true", help="Use testsrc2 instead of screen")
    p_rec.add_argument("--no-audio", action="store_true", help="Disable system audio capture")
    p_rec.add_argument("--quiet", action="store_true", help="Suppress progress line")
    p_rec.set_defaults(func=_cmd_record)
    return ap


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.version:
        print(f"SplitRec {__version__}")
        return 0
    if hasattr(args, "func"):
        return int(args.func(args))
    from splitrec.app import run_gui

    return run_gui([])


if __name__ == "__main__":
    raise SystemExit(main())
