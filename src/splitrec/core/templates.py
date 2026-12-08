"""Split-screen region templates (pure Python, physical pixels)."""

from __future__ import annotations

from splitrec.core.models import Region


def apply_template(
    template_id: str,
    screen_w: int,
    screen_h: int,
    monitor_id: str = "",
) -> list[Region]:
    """Return normalized physical-pixel regions for a named split template."""
    hw = (screen_w // 2) & ~1
    hh = (screen_h // 2) & ~1
    rw = screen_w - hw
    rh = screen_h - hh

    if template_id == "lr":
        raw = [
            Region(0, 0, hw, screen_h, name="左屏", index=1),
            Region(hw, 0, rw, screen_h, name="右屏", index=2),
        ]
    elif template_id == "tb":
        raw = [
            Region(0, 0, screen_w, hh, name="上屏", index=1),
            Region(0, hh, screen_w, rh, name="下屏", index=2),
        ]
    elif template_id == "quad":
        raw = [
            Region(0, 0, hw, hh, name="左上", index=1),
            Region(hw, 0, rw, hh, name="右上", index=2),
            Region(0, hh, hw, rh, name="左下", index=3),
            Region(hw, hh, rw, rh, name="右下", index=4),
        ]
    elif template_id == "tri":
        w1 = (screen_w // 3) & ~1
        w2 = w1
        w3 = (screen_w - w1 - w2) & ~1
        raw = [
            Region(0, 0, w1, screen_h, name="左栏", index=1),
            Region(w1, 0, w2, screen_h, name="中栏", index=2),
            Region(w1 + w2, 0, w3, screen_h, name="右栏", index=3),
        ]
    elif template_id == "portrait_9_16":
        pw = min(screen_w, int(screen_h * 9 / 16)) & ~1
        px = ((screen_w - pw) // 2) & ~1
        raw = [Region(px, 0, pw, screen_h, name="竖屏", index=1)]
    elif template_id == "full":
        raw = [Region(0, 0, screen_w, screen_h, name="整屏", index=1)]
    elif template_id == "clear":
        return []
    else:
        raise ValueError(f"Unknown template: {template_id!r}")

    out = []
    for r in raw:
        r.monitor_id = monitor_id
        out.append(r.normalized(screen_w, screen_h))
    return out
