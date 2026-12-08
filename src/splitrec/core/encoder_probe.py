"""Runtime FFmpeg encoder probing, caching, and per-region encoder assignment."""

from __future__ import annotations

import json
import platform
import subprocess
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path

from splitrec.core.models import RecordingProfile

CREATE_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0
HARDWARE_MARKERS = ("_nvenc", "_qsv", "_amf", "_mf", "_videotoolbox", "_vaapi", "_d3d12va")
PIXFMT_OVERRIDE = {
    "libopenh264": "yuv420p",
    "libx265": "yuv420p",
    "libsvtav1": "yuv420p",
    "libaom-av1": "yuv420p",
}

DEFAULT_CANDIDATES: dict[str, dict[str, list[str]]] = {
    "h264": {
        "Windows": ["h264_nvenc", "h264_qsv", "h264_amf", "h264_mf", "libx264", "libopenh264"],
        "Darwin": ["h264_videotoolbox", "libx264", "libopenh264"],
        "Linux": ["h264_nvenc", "h264_vaapi", "h264_qsv", "libx264", "libopenh264"],
    },
    "hevc": {
        "Windows": ["hevc_nvenc", "hevc_qsv", "hevc_amf", "libx265"],
        "Darwin": ["hevc_videotoolbox", "libx265"],
        "Linux": ["hevc_nvenc", "hevc_vaapi", "hevc_qsv", "libx265"],
    },
    "av1": {
        "Windows": ["av1_nvenc", "av1_qsv", "av1_amf", "libsvtav1"],
        "Darwin": ["libsvtav1"],
        "Linux": ["av1_nvenc", "av1_vaapi", "libsvtav1"],
    },
}


@dataclass(frozen=True)
class EncoderCapability:
    name: str
    ok: bool
    hardware: bool
    max_concurrent: int = 0  # 0 = unlimited / not capped (software)
    error: str = ""


@dataclass
class ProbeReport:
    ffmpeg_version: str
    os_name: str
    capabilities: dict[str, EncoderCapability] = field(default_factory=dict)

    def usable(self, candidates: list[str] | None = None) -> list[str]:
        if candidates is None:
            return [name for name, cap in self.capabilities.items() if cap.ok]
        return [
            name
            for name in candidates
            if (cap := self.capabilities.get(name)) is not None and cap.ok
        ]

    def to_dict(self) -> dict:
        return {
            "ffmpeg_version": self.ffmpeg_version,
            "os_name": self.os_name,
            "capabilities": {k: asdict(v) for k, v in self.capabilities.items()},
        }

    @classmethod
    def from_dict(cls, data: dict) -> ProbeReport:
        caps = {
            k: EncoderCapability(**v)
            for k, v in data.get("capabilities", {}).items()
        }
        return cls(
            ffmpeg_version=data.get("ffmpeg_version", ""),
            os_name=data.get("os_name", ""),
            capabilities=caps,
        )


def get_ffmpeg_version_line(ffmpeg_path: str) -> str:
    p = subprocess.run(
        [ffmpeg_path, "-hide_banner", "-version"],
        capture_output=True,
        creationflags=CREATE_NO_WINDOW,
        timeout=10,
    )
    lines = p.stdout.decode("utf-8", "replace").splitlines()
    return lines[0].strip() if lines else ""


def _compiled_encoders(ffmpeg_path: str) -> set[str]:
    p = subprocess.run(
        [ffmpeg_path, "-hide_banner", "-encoders"],
        capture_output=True,
        creationflags=CREATE_NO_WINDOW,
        timeout=10,
    )
    names: set[str] = set()
    for line in p.stdout.decode("utf-8", "replace").splitlines():
        parts = line.split()
        if len(parts) >= 2 and len(parts[0]) == 6 and parts[0][0] == "V":
            names.add(parts[1])
    return names


def _test_encode(
    ffmpeg_path: str,
    encoder: str,
    size: str,
    outputs: int,
    frames: int,
    timeout: float,
) -> tuple[bool, str]:
    pix = PIXFMT_OVERRIDE.get(encoder, "nv12")
    argv = [
        ffmpeg_path,
        "-hide_banner",
        "-loglevel",
        "error",
        "-f",
        "lavfi",
        "-i",
        f"testsrc2=size={size}:rate=30",
    ]
    if outputs == 1:
        argv += [
            "-vf", f"format={pix}", "-frames:v", str(frames), "-c:v", encoder, "-f", "null", "-"
        ]
    else:
        labels = "".join(f"[s{i}]" for i in range(outputs))
        branches = ";".join(f"[s{i}]format={pix}[o{i}]" for i in range(outputs))
        argv += ["-filter_complex", f"[0:v]split={outputs}{labels};{branches}"]
        for i in range(outputs):
            argv += [
                "-map", f"[o{i}]", "-frames:v", str(frames), "-c:v", encoder, "-f", "null", "-"
            ]
    try:
        p = subprocess.run(
            argv, capture_output=True, timeout=timeout, creationflags=CREATE_NO_WINDOW
        )
    except subprocess.TimeoutExpired:
        return False, "timeout"
    if p.returncode == 0:
        return True, ""
    lines = [ln.strip() for ln in p.stderr.decode("utf-8", "replace").splitlines() if ln.strip()]
    return False, (lines[0][:240] if lines else f"exit={p.returncode}")


def probe_encoders(
    ffmpeg_path: str,
    candidates: list[str] | None = None,
    size: str = "640x360",
    max_concurrency: int = 8,
    frames: int = 10,
    timeout: float = 20.0,
    cache_path: Path | None = None,
) -> ProbeReport:
    """Probe compiled encoders with real short encodes and optional JSON cache."""
    version_line = get_ffmpeg_version_line(ffmpeg_path)
    os_name = platform.system()

    if cache_path and cache_path.exists():
        try:
            cached = ProbeReport.from_dict(json.loads(cache_path.read_text(encoding="utf-8")))
            if cached.ffmpeg_version == version_line and cached.os_name == os_name and (
                candidates is None or all(c in cached.capabilities for c in candidates)
            ):
                return cached
        except (OSError, ValueError, TypeError):
            pass

    if candidates is None:
        seen: list[str] = []
        for codec_map in DEFAULT_CANDIDATES.values():
            for enc in codec_map.get(os_name, codec_map["Linux"]):
                if enc not in seen:
                    seen.append(enc)
        candidates = seen

    compiled = _compiled_encoders(ffmpeg_path)
    report = ProbeReport(ffmpeg_version=version_line, os_name=os_name)

    for enc in candidates:
        hw = enc.endswith(HARDWARE_MARKERS)
        if enc not in compiled:
            report.capabilities[enc] = EncoderCapability(enc, False, hw, 0, "not compiled")
            continue
        ok, err = _test_encode(ffmpeg_path, enc, size, 1, frames, timeout)
        if not ok:
            report.capabilities[enc] = EncoderCapability(enc, False, hw, 0, err)
            continue
        conc = 0
        if hw and max_concurrency > 1:
            # Quick test: try max_concurrency directly first; binary/step down only on failure.
            if _test_encode(ffmpeg_path, enc, size, max_concurrency, frames, timeout)[0]:
                conc = max_concurrency
            else:
                conc = 1
                for n in range(2, max_concurrency):
                    if _test_encode(ffmpeg_path, enc, size, n, frames, timeout)[0]:
                        conc = n
                    else:
                        break
        report.capabilities[enc] = EncoderCapability(enc, True, hw, conc)

    if cache_path:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        cache_path.write_text(
            json.dumps(report.to_dict(), indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
    return report


def candidates_for_profile(profile: RecordingProfile, os_name: str | None = None) -> list[str]:
    """Ordered list of candidate encoders matching profile.encoder and profile.codec."""
    os_key = os_name or platform.system()
    codec_table = DEFAULT_CANDIDATES.get(profile.codec, DEFAULT_CANDIDATES["h264"])
    defaults = list(codec_table.get(os_key, codec_table["Linux"]))
    if profile.encoder == "auto":
        return defaults

    # Allow shorthand names like "nvenc", "qsv", "amf", "x264" or full FFmpeg names.
    shorthand_map = {
        "nvenc": f"{profile.codec}_nvenc",
        "qsv": f"{profile.codec}_qsv",
        "amf": f"{profile.codec}_amf",
        "x264": "libx264",
        "x265": "libx265",
        "svtav1": "libsvtav1",
        "openh264": "libopenh264",
    }
    preferred = shorthand_map.get(profile.encoder, profile.encoder)
    ordered = [preferred] + [e for e in defaults if e != preferred]
    return ordered


def assign_encoders_for_regions(
    region_count: int,
    profile: RecordingProfile,
    report: ProbeReport,
    os_name: str | None = None,
) -> list[str]:
    """Assign a verified encoder to each region, respecting hardware concurrency limits."""
    if region_count <= 0:
        return []
    candidates = candidates_for_profile(profile, os_name=os_name)
    usable = report.usable(candidates)
    if not usable:
        usable = report.usable()
    if not usable:
        raise RuntimeError("No working FFmpeg video encoder found in probe report.")

    assigned: list[str] = []
    usage: dict[str, int] = {}
    for _ in range(region_count):
        chosen: str | None = None
        for enc in usable:
            cap = report.capabilities[enc]
            used = usage.get(enc, 0)
            if cap.max_concurrent == 0 or used < cap.max_concurrent:
                chosen = enc
                break
        if chosen is None:
            total_cap = sum(report.capabilities[e].max_concurrent for e in usable)
            raise RuntimeError(
                f"可用编码器并发上限不足：需要 {region_count} 路，当前总上限为 {total_cap} 路。"
                "请减少区域数量或启用无并发上限的软件编码器。"
            )
        usage[chosen] = usage.get(chosen, 0) + 1
        assigned.append(chosen)
    return assigned
