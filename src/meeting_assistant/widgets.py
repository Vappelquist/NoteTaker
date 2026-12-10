"""'Dark studio' look: palette, ttk theme and Canvas-drawn widgets that scale."""

from __future__ import annotations

import math
import sys
import tkinter as tk
from tkinter import font as tkfont
from tkinter import ttk
from typing import Callable

from .layout import lit_bars

PALETTE = {
    "bg": "#24272e",
    "strip": "#1d1f25",
    "field": "#2f333c",
    "field_hover": "#383d48",
    "text": "#e8eaef",
    "label": "#8b909c",
    "hint": "#6c717d",
    "red": "#ff4d5e",
    "red_hover": "#ff6b7a",
    "green": "#3ddc97",
    "amber": "#f5c542",
    "unlit": "#3a3f4a",
    "busy": "#4a4f5b",
    "error": "#ff8a95",
}
FONT = "Segoe UI"


def _mix(c1: str, c2: str, t: float) -> str:
    """Blend two #rrggbb colours (t=0 → c1, t=1 → c2)."""
    a = [int(c1[i : i + 2], 16) for i in (1, 3, 5)]
    b = [int(c2[i : i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(x + (y - x) * t):02x}" for x, y in zip(a, b))


def apply_dark_theme(root: tk.Tk) -> None:
    p = PALETTE
    root.configure(bg=p["bg"])
    style = ttk.Style(root)
    style.theme_use("clam")
    style.configure(".", background=p["bg"], foreground=p["text"], font=(FONT, 10))
    style.configure("TFrame", background=p["bg"])
    style.configure("Strip.TFrame", background=p["strip"])
    style.configure("TLabel", background=p["bg"], foreground=p["text"])
    style.configure("Strip.TLabel", background=p["strip"], foreground=p["label"], font=(FONT, 9))
    style.configure("Gear.TLabel", background=p["strip"], foreground=p["label"], font=(FONT, 13))
    style.configure("Field.TLabel", foreground=p["label"], font=(FONT, 8, "bold"))
    style.configure("Hint.TLabel", foreground=p["hint"], font=(FONT, 9))
    style.configure("Status.TLabel", foreground="#c3c7d0", font=(FONT, 10))
    style.configure("Error.TLabel", foreground=p["error"], font=(FONT, 10))
    field = dict(
        fieldbackground=p["field"],
        background=p["field"],
        foreground=p["text"],
        insertcolor=p["text"],
        bordercolor=p["field"],
        lightcolor=p["field"],
        darkcolor=p["field"],
        arrowcolor=p["label"],
        selectbackground=p["unlit"],
        selectforeground=p["text"],
        padding=(8, 6),
    )
    style.configure("TEntry", **field)
    style.configure("TCombobox", **field)
    for w in ("TEntry", "TCombobox"):
        style.map(
            w,
            fieldbackground=[("disabled", p["strip"]), ("readonly", p["field"])],
            foreground=[("disabled", p["hint"])],
            bordercolor=[("focus", p["unlit"])],
            lightcolor=[("focus", p["unlit"])],
            background=[("active", p["field_hover"])],
        )
    # the combobox drop-down list is a plain Tk listbox
    root.option_add("*TCombobox*Listbox.background", p["field"])
    root.option_add("*TCombobox*Listbox.foreground", p["text"])
    root.option_add("*TCombobox*Listbox.selectBackground", p["unlit"])
    root.option_add("*TCombobox*Listbox.selectForeground", p["text"])
    root.option_add("*TCombobox*Listbox.font", (FONT, 10))
    root.after(50, lambda: dark_title_bar(root))


def dark_title_bar(root: tk.Tk) -> None:
    """Ask Windows 10/11 to draw this window's title bar dark. Ignored elsewhere."""
    if sys.platform != "win32":
        return
    try:
        import ctypes

        hwnd = ctypes.windll.user32.GetParent(root.winfo_id())
        value = ctypes.c_int(1)
        for attr in (20, 19):  # DWMWA_USE_IMMERSIVE_DARK_MODE (newer, older builds)
            if ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(value), 4) == 0:
                break
    except Exception:
        pass


class RoundButton(tk.Canvas):
    """Big round record/stop button. States: idle (●), recording (■, pulsing glow), busy (grey)."""

    BASE_D = 74
    CAPTIONS = {"idle": "Start", "recording": "Stop", "busy": "Saving…"}

    def __init__(self, master, command: Callable[[], None]):
        self._scale = 1.0
        self._d = self.BASE_D
        self._pad = 12
        self._font = tkfont.Font(family=FONT, size=-13, weight="bold")
        size = self._d + 2 * self._pad
        super().__init__(
            master, width=size, height=size + self._caption_h(), bg=PALETTE["bg"], highlightthickness=0, cursor="hand2"
        )
        self._command = command
        self._state = "idle"
        self._hover = False
        self._phase = 0.0
        self._pulse_job = None
        self.bind("<ButtonRelease-1>", self._on_click)
        self.bind("<Enter>", lambda e: self._set_hover(True))
        self.bind("<Leave>", lambda e: self._set_hover(False))
        self.bind("<Destroy>", lambda e: self._stop_pulse())
        self._draw()

    @property
    def state(self) -> str:
        return self._state

    @property
    def caption(self) -> str:
        return self.CAPTIONS[self._state]

    def _caption_h(self) -> int:
        return round(self._font.metrics("linespace") * 1.4)

    def set_state(self, state: str) -> None:
        if state not in ("idle", "recording", "busy"):
            raise ValueError(state)
        self._state = state
        self.config(cursor="arrow" if state == "busy" else "hand2")
        if state == "recording":
            self._start_pulse()
        else:
            self._stop_pulse()
        self._draw()

    def set_scale(self, scale: float) -> None:
        if abs(scale - self._scale) < 0.01:
            return
        self._scale = scale
        self._d = round(self.BASE_D * scale)
        self._pad = round(12 * scale)
        self._font.configure(size=-round(13 * scale))
        size = self._d + 2 * self._pad
        self.config(width=size, height=size + self._caption_h())
        self._draw()

    def _set_hover(self, on: bool) -> None:
        self._hover = on
        self._draw()

    def _on_click(self, e) -> None:
        c = self._pad + self._d / 2
        if (e.x - c) ** 2 + (e.y - c) ** 2 > (self._d / 2 + self._pad) ** 2:
            return  # outside the button (and its glow)
        if self._state != "busy":
            self._command()

    def _start_pulse(self) -> None:
        if self._pulse_job is None:
            self._pulse_job = self.after(60, self._pulse)

    def _stop_pulse(self) -> None:
        if self._pulse_job is not None:
            try:
                self.after_cancel(self._pulse_job)
            except tk.TclError:
                pass
            self._pulse_job = None
        self._phase = 0.0

    def _pulse(self) -> None:
        self._phase = (self._phase + 0.06 / 1.6) % 1.0  # one breath every 1.6 s
        self._draw()
        self._pulse_job = self.after(60, self._pulse)

    def _draw(self) -> None:
        p, d, pad = PALETTE, self._d, self._pad
        self.delete("all")
        c = pad + d / 2
        if self._state == "busy":
            fill = p["busy"]
        else:
            fill = p["red_hover"] if self._hover else p["red"]
        if self._state == "recording":
            breath = (1 - math.cos(self._phase * 2 * math.pi)) / 2  # 0..1..0
            for i, strength in ((3, 0.10), (2, 0.18), (1, 0.28)):
                r = d / 2 + pad * i / 3 * (0.6 + 0.4 * breath)
                self.create_oval(c - r, c - r, c + r, c + r, fill=_mix(p["bg"], p["red"], strength), width=0)
        self.create_oval(c - d / 2, c - d / 2, c + d / 2, c + d / 2, fill=fill, width=0)
        if self._state == "recording":
            s = d * 0.16
            self._rounded_rect(c - s, c - s, c + s, c + s, r=s * 0.3, fill="#ffffff")
        elif self._state == "idle":
            r = d * 0.14
            self.create_oval(c - r, c - r, c + r, c + r, fill="#ffffff", width=0)
        else:
            r = d * 0.05
            for dx in (-2.5, 0, 2.5):
                x = c + dx * r * 1.6
                self.create_oval(x - r, c - r, x + r, c + r, fill=p["text"], width=0)
        label_color = p["hint"] if self._state == "busy" else p["label"]
        self.create_text(c, 2 * pad + d + self._caption_h() / 2, text=self.caption, fill=label_color, font=self._font)

    def _rounded_rect(self, x1, y1, x2, y2, r, **kw):
        pts = [x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r, x2, y2 - r, x2, y2,
               x2 - r, y2, x1 + r, y2, x1, y2, x1, y2 - r, x1, y1 + r, x1, y1]  # fmt: skip
        return self.create_polygon(pts, smooth=True, width=0, **kw)


class LevelMeter(tk.Canvas):
    """Segmented level meter: rising bars, green, the loudest three amber."""

    N = 16
    BASE_H = 34

    def __init__(self, master):
        self._scale = 1.0
        w, h = self._size()
        super().__init__(master, width=w, height=h, bg=PALETTE["bg"], highlightthickness=0)
        self._lit = 0
        self._draw()

    @property
    def lit(self) -> int:
        return self._lit

    def _size(self) -> tuple[int, int]:
        s = self._scale
        bar, gap = 6 * s, 3.5 * s
        return round(self.N * bar + (self.N - 1) * gap), round(self.BASE_H * s)

    def set_level(self, level: float) -> None:
        lit = lit_bars(level, self.N)
        if lit != self._lit:
            self._lit = lit
            self._draw()

    def set_scale(self, scale: float) -> None:
        if abs(scale - self._scale) < 0.01:
            return
        self._scale = scale
        w, h = self._size()
        self.config(width=w, height=h)
        self._draw()

    def _draw(self) -> None:
        p, s = PALETTE, self._scale
        self.delete("all")
        bar, gap = 6 * s, 3.5 * s
        h = self.BASE_H * s
        for i in range(self.N):
            bh = h * (0.28 + 0.72 * i / (self.N - 1))
            x = i * (bar + gap)
            if i < self._lit:
                color = p["amber"] if i >= self.N - 3 else p["green"]
            else:
                color = p["unlit"]
            # plain bars: Tk canvas has no anti-aliasing, so round caps look lumpy
            self.create_rectangle(round(x), round(h - bh), round(x + bar), round(h), fill=color, width=0)


class TimerDisplay(tk.Canvas):
    """Large timer with a glowing red dot while recording."""

    BASE_SIZE = 34

    def __init__(self, master):
        self._scale = 1.0
        self.text = "Ready"
        self.recording = False
        self._font = tkfont.Font(family=FONT, size=-self.BASE_SIZE, weight="bold")
        super().__init__(master, width=260, height=56, bg=PALETTE["bg"], highlightthickness=0)
        self._draw()

    @property
    def font_size(self) -> int:
        return abs(int(self._font.cget("size")))

    def set(self, text: str, recording: bool) -> None:
        if text != self.text or recording != self.recording:
            self.text, self.recording = text, recording
            self._draw()

    def set_scale(self, scale: float) -> None:
        if abs(scale - self._scale) < 0.01:
            return
        self._scale = scale
        self._font.configure(size=-round(self.BASE_SIZE * scale))
        self._draw()

    def _draw(self) -> None:
        p, s = PALETTE, self._scale
        self.delete("all")
        # size the canvas for the widest text this widget shows ("00:00:00")
        tw = max(self._font.measure("00:00:00"), self._font.measure(self.text))
        dot = round(11 * s)
        gap = round(10 * s)
        width = tw + 2 * (dot + gap) + 4
        height = round(self.font_size * 1.5)
        self.config(width=width, height=height)
        cx, cy = width / 2, height / 2
        self.create_text(cx, cy, text=self.text, fill=p["text"], font=self._font)
        if self.recording:
            x = cx - self._font.measure(self.text) / 2 - gap - dot / 2
            g = dot * 0.9
            self.create_oval(x - g, cy - g, x + g, cy + g, fill=_mix(p["bg"], p["red"], 0.25), width=0)
            self.create_oval(x - dot / 2, cy - dot / 2, x + dot / 2, cy + dot / 2, fill=p["red"], width=0)
