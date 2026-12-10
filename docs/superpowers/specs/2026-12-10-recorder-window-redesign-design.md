# Recorder window redesign: "Dark studio"

Date: 2026-12-10 · Size: small change · Status: draft, awaiting approval

## Intent
The recorder window works but looks like plain grey Windows widgets. The user wants
it nicer to look at: a good colour scheme and layout. They picked mockup **A · Dark
studio** and want the window **resizable, with a layout that adapts** to its size.

## Goals
- Dark studio look: charcoal background, glowing red round record/stop button,
  green segmented level meter (amber when loud), large tabular timer.
- Freely resizable window; layout switches between one and two columns and the
  timer, meter and button scale with the window.
- Window size and position remembered between runs.

## Non-goals / anti-goals
- No change to recording, transcription, recovery or the MCP server.
- No new dependencies.
- Must not get harder to use mid-meeting: Start/Stop stays the biggest thing on screen.

## Approaches
| | Approach | Trade-off |
|---|---|---|
| **1 (chosen)** | Stay on tkinter: ttk "clam" theme recoloured + hand-drawn Canvas widgets (button, meter, timer) | No deps, only `gui.py` changes, scales cleanly; input fields have square corners |
| 2 | CustomTkinter | Rounded fields out of the box; extra dependency, scaling widgets is fiddlier |
| (3) | Qt / PySide6 | Best looking; rewrite + 100 MB+ dependency, overkill for one window |

## Design

**Palette** (from mockup A):
- window `#24272e`, title strip `#1d1f25`, fields `#2f333c`
- text `#e8eaef`, labels `#8b909c`, hints `#6c717d`
- record red `#ff4d5e`, meter green `#3ddc97`, loud `#f5c542`, unlit `#3a3f4a`
- error text `#ff8a95`

Font: Segoe UI. The timer uses a fixed-width digit font (Consolas or Segoe UI with
tabular digits) so it doesn't jitter.

**Widgets**
- Title: a dark entry. Mic: a dark readonly combobox, styled via ttk "clam".
- Small uppercase field labels.
- **Round button** (Canvas):
  - idle: red circle with a white dot, label "Start"
  - recording: red circle with a white rounded square, soft glow ring, pulsing slowly
  - finishing / disabled: grey
  - clickable, with a hover highlight
- **Meter** (Canvas): 16 rounded bars. The lit count follows the level; the top 3 lit bars turn amber.
- **Timer** (Canvas text): `00:42:17` with a red dot while recording, "Ready" when idle.
- Status line plus hint line, as today.
- **Settings:** the native menu bar can't be darkened on Windows, so it's replaced by a
  ⚙ button in the top-right corner that opens the same menu as a popup.
- **Dark title bar:** use the Windows dark title bar (`DwmSetWindowAttribute`,
  attribute 20), ignoring failure on older Windows.

**Adaptive layout** (recomputed on `<Configure>`), as a pure function
`compute_layout(width, height) -> Layout`:
- `mode = "wide"` when `width >= 620` and `width >= 1.25 * height`; otherwise `"narrow"`.
- **Narrow:** one column, top to bottom: title, mic, timer, meter, button, status, hint.
- **Wide:** left column (~40%) holds title, mic, status and hint. Right column holds a
  large timer, meter and button.
- `scale`: from the space the recorder area gets, relative to the mockup size
  (≈340×300 for that area), clamped to 1.0–2.5. It multiplies:
  - button diameter (base 74 px)
  - timer font size (base 34)
  - meter height (base 34) and width
- **Minimum window size:** 360×520 (narrow, scale 1, like the mockup).

**Remembered geometry:** new `Settings.window_geometry: str | None` (Tk geometry string),
saved on close and applied on start. If it would put the window off-screen, fall back
to the default.

## Testing
- `compute_layout`:
  - mode thresholds
  - scale clamping at the minimum and very large sizes
  - wide mode puts the recorder in the right column
- `Settings.window_geometry`: round-trips, and old settings files without it still load.
- Window smoke test: open it, resize to narrow then wide, and check no Tk errors.
- A screenshot of each mode for the user.

## Left to the builder
Exact spacing values, pulse animation timing, and the hover colour.
