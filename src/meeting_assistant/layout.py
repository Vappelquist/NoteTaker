"""Pure layout maths for the recorder window (no Tk, so it is easy to test)."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass

MIN_W, MIN_H = 360, 520
WIDE_MIN_W = 620
WIDE_RATIO = 1.25
FIELDS_H = 210  # title + mic fields at the top in narrow mode
BASE_REC_W, BASE_REC_H = MIN_W, MIN_H - FIELDS_H  # recorder area at the minimum window = scale 1
MAX_SCALE = 2.5


@dataclass(frozen=True)
class Layout:
    mode: str  # "narrow" | "wide"
    scale: float
    left_width: int
    rec_width: int
    rec_height: int


def _clamp(x: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, x))


def compute_layout(width: int, height: int) -> Layout:
    width, height = max(0, int(width)), max(0, int(height))
    if width >= WIDE_MIN_W and width >= WIDE_RATIO * height:
        left = int(width * 0.4)
        rec_w, rec_h, mode = width - left, height, "wide"
    else:
        left, rec_w, rec_h, mode = 0, width, max(0, height - FIELDS_H), "narrow"
    scale = _clamp(min(rec_w / BASE_REC_W, rec_h / BASE_REC_H), 1.0, MAX_SCALE)
    return Layout(mode, round(scale, 3), left, rec_w, rec_h)


def lit_bars(level: float, n: int = 16) -> int:
    """How many meter bars to light for an RMS level (speech is roughly 0.05-0.25)."""
    if level is None or math.isnan(level):
        return 0
    return round(_clamp(level * 4, 0.0, 1.0) * n)


_GEOM = re.compile(r"^(\d+)x(\d+)([+-]-?\d+)([+-]-?\d+)$")


def geometry_on_screen(geometry: str, screen_w: int, screen_h: int) -> bool:
    """True if at least 100x50 px of a Tk 'WxH+X+Y' window would be on the screen."""
    m = _GEOM.match(geometry or "")
    if not m:
        return False
    w, h = int(m.group(1)), int(m.group(2))
    x, y = int(m.group(3).replace("+-", "-").lstrip("+")), int(m.group(4).replace("+-", "-").lstrip("+"))
    visible_w = min(x + w, screen_w) - max(x, 0)
    visible_h = min(y + h, screen_h) - max(y, 0)
    return visible_w >= 100 and visible_h >= 50
