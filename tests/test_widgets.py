import tkinter as tk

import pytest

from meeting_assistant import gui
from meeting_assistant.widgets import LevelMeter, RoundButton, TimerDisplay


@pytest.fixture(scope="module")
def _tk_main():
    # One Tk interpreter per module: creating many in one process on Windows
    # intermittently fails with "Can't find a usable tk.tcl".
    root = tk.Tk()
    root.withdraw()
    yield root
    root.destroy()


@pytest.fixture
def tk_root(_tk_main):
    win = tk.Toplevel(_tk_main)
    win.geometry("+40+40")
    yield win
    win.destroy()


def _click(widget):
    widget.update()  # clicks only reach widgets that are shown
    w, h = int(widget["width"]), int(widget["height"])
    widget.event_generate("<ButtonRelease-1>", x=w // 2, y=h // 2)
    widget.update()


def test_round_button_states_and_click(tk_root):
    hits = []
    b = RoundButton(tk_root, command=lambda: hits.append(1))
    b.pack()
    b.set_state("recording")
    _click(b)
    b.set_state("busy")
    _click(b)
    assert hits == [1] and b.state == "busy"


def test_round_button_click_outside_circle_ignored(tk_root):
    hits = []
    b = RoundButton(tk_root, command=lambda: hits.append(1))
    b.pack()
    b.event_generate("<ButtonRelease-1>", x=1, y=1)
    b.update()
    assert hits == []


def test_meter_lights_bars(tk_root):
    m = LevelMeter(tk_root)
    m.set_level(0.125)
    assert m.lit == 8
    m.set_level(float("nan"))
    assert m.lit == 0


def test_widgets_scale(tk_root):
    b = RoundButton(tk_root, command=lambda: None)
    b.set_scale(2.0)
    t = TimerDisplay(tk_root)
    t.set_scale(2.0)
    m = LevelMeter(tk_root)
    m.set_scale(2.0)
    assert int(b["width"]) >= 2 * 74
    assert t.font_size >= 2 * 34
    assert int(m["height"]) >= 2 * 34


def test_timer_text(tk_root):
    t = TimerDisplay(tk_root)
    t.set("00:42:17", recording=True)
    assert t.text == "00:42:17" and t.recording


class _StubTranscriber:
    model_name = "stub"

    def __init__(self, *a, **k):
        pass

    def load(self):
        pass


def make_app(root, monkeypatch, tmp_path):
    monkeypatch.setattr(gui, "WhisperTranscriber", _StubTranscriber)
    monkeypatch.setattr(gui, "find_recoverable", lambda root: [])
    monkeypatch.setattr(gui, "save_settings", lambda s, p=None: None)
    monkeypatch.setattr(gui, "load_settings", lambda p=None: gui.Settings(meetings_dir=tmp_path))
    monkeypatch.setattr(gui, "list_input_devices", lambda: ["Mic A"])
    return gui.App(root)


def test_relayout_keeps_recording_state(tk_root, monkeypatch, tmp_path):
    app = make_app(tk_root, monkeypatch, tmp_path)
    app.button.set_state("recording")
    app.timer.set("00:01:00", True)
    assert app.relayout(1000, 600).mode == "wide"
    assert app.relayout(360, 520).mode == "narrow"
    assert app.button.state == "recording" and app.timer.text == "00:01:00"


def test_relayout_wide_scales_widgets(tk_root, monkeypatch, tmp_path):
    app = make_app(tk_root, monkeypatch, tmp_path)
    small = int(app.button["width"])
    app.relayout(1400, 900)
    tk_root.update_idletasks()
    assert int(app.button["width"]) > small


def test_relayout_respects_display_scaling(tk_root, monkeypatch, tmp_path):
    app = make_app(tk_root, monkeypatch, tmp_path)
    app.ui = 1.25  # 125% Windows display scaling
    lay = app.relayout(1250, 750)  # = 1000x600 at 96 dpi
    tk_root.update_idletasks()
    assert lay.mode == "wide" and lay.left_width == 400
    assert int(app.button["width"]) >= round((74 + 24) * lay.scale * 1.25) - 1


def test_round_button_caption_follows_state(tk_root):
    b = RoundButton(tk_root, command=lambda: None)
    assert b.caption == "Start"
    b.set_state("recording")
    assert b.caption == "Stop"
    b.set_state("busy")
    assert b.caption == "Saving…"
