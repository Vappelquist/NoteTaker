# Recorder Window Redesign Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Restyle the recorder window as "Dark studio" with drawn widgets and a resizable, adaptive layout.

**Architecture:**
- Pure layout maths lives in `layout.py`, so it can be tested without Tk.
- Canvas-drawn widgets (round button, level meter, timer) live in `widgets.py`.
- `gui.py` keeps its behaviour (session polling, recovery, settings) and swaps its view for the new widgets, re-laying them out on `<Configure>`.

**Tech Stack:** tkinter / ttk ("clam" theme), Canvas, ctypes (DWM dark title bar), pytest.

**Spec:** `docs/superpowers/specs/2026-12-10-recorder-window-redesign-design.md`

## Global Constraints
- No new dependencies. No changes to session/recorder/transcriber/store/mcp_server behaviour.
- Palette:

  | Use | Colour |
  |---|---|
  | Background | `#24272e` |
  | Strip | `#1d1f25` |
  | Field | `#2f333c` |
  | Text | `#e8eaef` |
  | Label | `#8b909c` |
  | Hint | `#6c717d` |
  | Red | `#ff4d5e` |
  | Green | `#3ddc97` |
  | Amber | `#f5c542` |
  | Unlit | `#3a3f4a` |
  | Error | `#ff8a95` |

- Minimum window size 360×520. Wide mode when `w >= 620 and w >= 1.25*h`. Scale clamped to 1.0–2.5.
- Base sizes at scale 1: button 74 px, timer font 34, meter height 34. The meter has 16 bars; the top 3 lit bars are amber.
- Start/Stop stays the largest control.

## Review Focus
1. **Resizing during a recording** must not interrupt polling or reset the timer or button state. Covered by `test_relayout_keeps_recording_state`.
2. **A saved geometry from a disconnected second monitor** must fall back to the default and stay on-screen. Covered by `test_offscreen_geometry_rejected`.
3. **An old settings.json without `window_geometry`** must still load. Covered by `test_settings_without_geometry_loads`.
4. **Level values outside 0–1** (clipping, NaN) must not crash the meter. Covered by `test_lit_bars_clamps`.
5. **A very small or zero-size `<Configure>` event** (minimise) must not divide by zero or shrink the scale below 1. Covered by `test_layout_tiny_sizes`.

---

### Task 1: Layout maths and remembered geometry

**Files:**
- Create: `src/meeting_assistant/layout.py`
- Modify: `src/meeting_assistant/config.py` (add field)
- Test: `tests/test_layout.py`, `tests/test_config.py`

**Interfaces:**
- Produces:
  - `Layout` dataclass (frozen):
    - `mode: str` (`"narrow"|"wide"`)
    - `scale: float`
    - `left_width: int` (0 in narrow mode)
    - `rec_width: int`, `rec_height: int` (the size of the recorder area)
  - `compute_layout(width: int, height: int) -> Layout`. Narrow: `rec_width = width`, `rec_height = height - 210` (the fields take the top part). Wide: `left_width = int(width * 0.4)`, `rec_width = width - left_width`, `rec_height = height`. `scale = clamp(min(rec_width/340, rec_height/300), 1.0, 2.5)`.
  - `lit_bars(level: float, n: int = 16) -> int`: `round(clamp(level*4, 0, 1) * n)`. NaN → 0.
  - `geometry_on_screen(geometry: str, screen_w: int, screen_h: int) -> bool`: parses `"WxH+X+Y"`. True if at least 100×50 px of the window is inside the screen.
  - `Settings.window_geometry: str | None = None` (load/save round-trip).

- [ ] **Step 1: Failing tests**

```python
def test_narrow_default():
    l = compute_layout(360, 520)
    assert l.mode == "narrow" and l.scale == 1.0 and l.left_width == 0

def test_wide_mode_threshold():
    assert compute_layout(619, 400).mode == "narrow"
    assert compute_layout(700, 560).mode == "wide"      # 700 >= 1.25*560
    assert compute_layout(700, 600).mode == "narrow"    # too tall for wide

def test_wide_splits_columns():
    l = compute_layout(1000, 600)
    assert l.left_width == 400 and l.rec_width == 600 and l.rec_height == 600

def test_scale_grows_and_clamps():
    assert 1.0 < compute_layout(600, 900).scale <= 2.5
    assert compute_layout(4000, 3000).scale == 2.5

def test_layout_tiny_sizes():
    for w, h in [(0, 0), (1, 1), (100, 50)]:
        assert compute_layout(w, h).scale == 1.0

def test_lit_bars_clamps():
    assert lit_bars(0) == 0 and lit_bars(0.25) == 16 and lit_bars(5) == 16
    assert lit_bars(-1) == 0 and lit_bars(float("nan")) == 0
    assert lit_bars(0.125) == 8

def test_offscreen_geometry_rejected():
    assert geometry_on_screen("400x600+100+100", 1920, 1080)
    assert not geometry_on_screen("400x600+2500+100", 1920, 1080)   # 2nd monitor gone
    assert not geometry_on_screen("garbage", 1920, 1080)

# tests/test_config.py
def test_settings_geometry_roundtrip(tmp_path): ...  # save "500x700+10+20", load equal
def test_settings_without_geometry_loads(tmp_path): ...  # json without the key → None
```

- [ ] **Step 2: Run, expect FAIL.** Run `uv run pytest tests/test_layout.py tests/test_config.py -q`.
- [ ] **Step 3: Implement** `layout.py` and the config field.
- [ ] **Step 4: Run, expect PASS. Commit:** `feat: adaptive layout maths and remembered window size`.

---

### Task 2: Dark studio widgets and window

**Files:**
- Create: `src/meeting_assistant/widgets.py`
- Modify: `src/meeting_assistant/gui.py`
- Test: `tests/test_widgets.py` (Tk tests; skip if no display)

**Interfaces:**
- Consumes: `compute_layout`, `lit_bars`, `geometry_on_screen`, `Settings.window_geometry`.
- Produces:
  - `widgets.PALETTE: dict[str, str]`, with keys `bg, strip, field, text, label, hint, red, green, amber, unlit, error`
  - `RoundButton(master, command)` (a Canvas), with:
    - `set_state(state: str)`, where state is `"idle"|"recording"|"busy"`
    - `set_scale(scale: float)`
    - read-only `state`
    - click calls `command` only when the state is not `"busy"`
  - `LevelMeter(master)` (a Canvas), with `set_level(level: float)`, `set_scale(scale)` and read-only `lit: int`
  - `TimerDisplay(master)` (a Canvas), with `set(text: str, recording: bool)` and `set_scale(scale)`
  - `apply_dark_theme(root: tk.Tk) -> None`: sets ttk "clam" colours for TEntry, TCombobox, TLabel and TFrame, and enables the DWM dark title bar (errors ignored)
  - In `gui.App`: `relayout(width: int, height: int) -> Layout` repositions frames via `grid` for narrow/wide and calls `set_scale` on the widgets. It is bound to `<Configure>` on the root and debounced 30 ms.
  - The menu bar is replaced by a ⚙ label button that posts the existing settings `tk.Menu` with `tk_popup`.
  - Geometry: applied in `__init__` when `geometry_on_screen(...)`; `root.minsize(360, 520)`; saved in `on_close` before destroy.

- [ ] **Step 1: Failing tests** (`root = tk.Tk(); root.withdraw()` fixture, skip on `TclError`)

```python
def test_round_button_states_and_click(tk_root):
    hits = []
    b = RoundButton(tk_root, command=lambda: hits.append(1))
    b.set_state("recording"); b.event_generate("<Button-1>", x=40, y=40); b.update()
    b.set_state("busy");      b.event_generate("<Button-1>", x=40, y=40); b.update()
    assert hits == [1] and b.state == "busy"

def test_meter_lights_bars(tk_root):
    m = LevelMeter(tk_root); m.set_level(0.125)
    assert m.lit == 8

def test_widgets_scale(tk_root):
    b = RoundButton(tk_root, command=lambda: None); b.set_scale(2.0); b.update_idletasks()
    assert int(b["width"]) >= 2 * 74

def test_relayout_keeps_recording_state(tk_root, monkeypatch):
    app = make_app(tk_root)              # App with model loading stubbed out
    app.button.set_state("recording"); app.timer.set("00:01:00", True)
    assert app.relayout(1000, 600).mode == "wide"
    assert app.relayout(360, 520).mode == "narrow"
    assert app.button.state == "recording"
```

`make_app` monkeypatches `gui.WhisperTranscriber` with a stub whose `load()` does nothing, and `gui.find_recoverable` to return `[]`.

- [ ] **Step 2: Run, expect FAIL.**
- [ ] **Step 3: Implement** `widgets.py`, then rework `gui.py` to use them, keeping all existing behaviour: status queue, recovery offer, quiet/disk warnings, non-blocking close, model-change guard.
- [ ] **Step 4: Run the full suite, expect PASS. Commit:** `feat: dark studio recorder window`.

---

### Task 3: Visual check

- [ ] **Step 1:** Run a script that opens the app, fakes a recording state (level 0.15, timer 00:42:17), and saves screenshots at 380×560 (narrow) and 1000×600 (wide) to `docs/images/`. Use `PIL.ImageGrab` if it's available; otherwise use the computer-use screenshot tool.
- [ ] **Step 2:** Compare against mockup A and fix any obvious spacing or colour issues. Commit `docs: recorder window screenshots`, then send the screenshots to the user.
