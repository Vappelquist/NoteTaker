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


_GEOM = re.compile(r"^(\d+)x(\d+)\+(-?\d+)\+(-?\d+)$")
TITLE_BAR_H = 30


def geometry_on_screen(geometry, screen_w: int, screen_h: int, origin: tuple[int, int] = (0, 0)) -> bool:
    """True if a Tk 'WxH+X+Y' geometry is safe to restore on the desktop.

    The desktop is screen_w x screen_h starting at origin (on Windows, the virtual
    screen spanning all monitors). At least 100 px of the window's width must be
    visible and its title bar must be on the desktop, so it can be dragged back.
    Anything malformed is rejected.
    """
    if not isinstance(geometry, str):
        return False
    m = _GEOM.match(geometry)
    if not m:
        return False
    w, h, x, y = (int(g) for g in m.groups())
    ox, oy = origin
    visible_w = min(x + w, ox + screen_w) - max(x, ox)
    title_on_screen = oy <= y <= oy + screen_h - TITLE_BAR_H
    return visible_w >= 100 and h >= 50 and title_on_screen
