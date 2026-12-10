"""The recorder window. All logic lives in RecordingSession; this only displays and polls it."""

from __future__ import annotations

import os
import queue
import shutil
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from .config import Settings, load_settings, save_settings
from .layout import MIN_H, MIN_W, Layout, compute_layout, geometry_on_screen
from .recorder import MicSource, list_input_devices
from .session import RecordingSession, recover
from .store import find_recoverable
from .transcriber import MODEL_SIZES, WhisperTranscriber
from .transcript import format_timestamp
from .widgets import FONT, PALETTE, LevelMeter, RoundButton, TimerDisplay, apply_dark_theme

DEFAULT_MIC = "(system default)"
LANGUAGES = {"sv": "Swedish", "en": "English", "auto": "Auto-detect (mixed)"}
SILENT_WARN_S = 60
LOW_DISK_BYTES = 500 * 1024 * 1024
DEFAULT_W, DEFAULT_H = 380, 560


class App:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.settings: Settings = load_settings()
        self.session: RecordingSession | None = None
        self.transcriber: WhisperTranscriber | None = None
        self._quiet_since: float | None = None
        self._status_override: tuple[str, str] | None = None
        self._done_shown = False
        self._ui_queue: queue.Queue = queue.Queue()  # status messages from worker threads
        self._closing = False
        self._layout: Layout | None = None
        self._relayout_job = None

        root.title("Meeting Assistant")
        self.ui = root.winfo_fpixels("1i") / 96.0  # display scaling (1.25 at 125%)
        root.minsize(self.px(MIN_W), self.px(MIN_H))
        geom = self.settings.window_geometry
        if geometry_on_screen(geom, *_desktop_bounds(root)):
            root.geometry(geom)
        else:
            root.geometry(f"{self.px(DEFAULT_W)}x{self.px(DEFAULT_H)}")
        root.protocol("WM_DELETE_WINDOW", self.on_close)
        apply_dark_theme(root)
        self._build_menu()
        self._build_view()

        root.bind("<Configure>", self._on_configure)
        self.relayout(*self._window_size())
        self._load_model_async()
        root.after(300, self._offer_recovery)
        root.after(150, self._tick)

    def px(self, n: float) -> int:
        """Convert a size designed at 96 dpi to real pixels on this display."""
        return round(n * getattr(self, "ui", 1.0))

    # --- view ------------------------------------------------------------------------
    def _build_view(self):
        root = self.root
        root.columnconfigure(0, weight=1)
        root.rowconfigure(1, weight=1)

        strip = ttk.Frame(root, style="Strip.TFrame", padding=(self.px(14), self.px(6)))
        strip.grid(row=0, column=0, sticky="we")
        ttk.Label(strip, text="MEETING ASSISTANT", style="Strip.TLabel").pack(side="left")
        gear = ttk.Label(strip, text="⚙", style="Gear.TLabel", cursor="hand2")
        gear.pack(side="right")
        gear.bind("<Button-1>", lambda e: self.settings_menu.tk_popup(e.x_root, e.y_root))
        self.gear = gear

        body = ttk.Frame(root, padding=(self.px(22), self.px(16), self.px(22), self.px(16)))
        body.grid(row=1, column=0, sticky="nsew")
        self.body = body

        # title + mic
        self.fields = ttk.Frame(body)
        ttk.Label(self.fields, text="TITLE", style="Field.TLabel").pack(anchor="w")
        self.title_var = tk.StringVar()
        self.title_entry = ttk.Entry(self.fields, textvariable=self.title_var, font=(FONT, 11))
        self.title_entry.pack(fill="x", pady=(self.px(3), self.px(12)))
        ttk.Label(self.fields, text="MICROPHONE", style="Field.TLabel").pack(anchor="w")
        self.mic_var = tk.StringVar()
        self.mic_box = ttk.Combobox(self.fields, textvariable=self.mic_var, state="readonly", font=(FONT, 11))
        self.mic_box.pack(fill="x", pady=(self.px(3), 0))
        self.mic_box.bind("<Button-1>", lambda e: self._refresh_mics())
        self._refresh_mics()

        # recorder: timer, meter, button (centred, grows with the window)
        self.rec = ttk.Frame(body)
        self.rec.columnconfigure(0, weight=1)
        self.rec.rowconfigure(0, weight=1)
        self.rec.rowconfigure(4, weight=1)
        self.timer = TimerDisplay(self.rec)
        self.timer.grid(row=1, column=0, pady=(0, self.px(6)))
        self.meter = LevelMeter(self.rec)
        self.meter.grid(row=2, column=0, pady=(self.px(4), self.px(18)))
        self.button = RoundButton(self.rec, command=self.toggle)
        self.button.grid(row=3, column=0)

        # status + hint
        self.info = ttk.Frame(body)
        self.status = ttk.Label(self.info, text="", style="Status.TLabel", justify="center", anchor="center")
        self.status.pack(fill="x")
        self.hint = ttk.Label(
            self.info, text="Keep the laptop lid open while recording", style="Hint.TLabel", anchor="center"
        )
        self.hint.pack(fill="x", pady=(self.px(4), 0))

    def _window_size(self) -> tuple[int, int]:
        self.root.update_idletasks()
        return self.root.winfo_width(), self.root.winfo_height()

    def _on_configure(self, event):
        if event.widget is not self.root:
            return
        if self._relayout_job is not None:
            self.root.after_cancel(self._relayout_job)
        self._relayout_job = self.root.after(30, lambda: self.relayout(event.width, event.height))

    def relayout(self, width: int, height: int) -> Layout:
        self._relayout_job = None
        lay = compute_layout(width / self.ui, height / self.ui)  # in 96-dpi units
        if self._layout is None or lay.mode != self._layout.mode:
            for w in (self.fields, self.rec, self.info):
                w.grid_forget()
            b = self.body
            for i in range(3):
                b.columnconfigure(i, weight=0, minsize=0)
                b.rowconfigure(i, weight=0)
            if lay.mode == "narrow":
                b.columnconfigure(0, weight=1)
                b.rowconfigure(1, weight=1)
                self.fields.grid(row=0, column=0, sticky="we")
                self.rec.grid(row=1, column=0, sticky="nsew", pady=(self.px(8), self.px(8)))
                self.info.grid(row=2, column=0, sticky="we")
                self.status.configure(justify="center", anchor="center")
                self.hint.configure(anchor="center")
            else:
                b.columnconfigure(0, weight=2)
                b.columnconfigure(1, minsize=self.px(28))  # gutter
                b.columnconfigure(2, weight=3)
                b.rowconfigure(1, weight=1)
                self.fields.grid(row=0, column=0, sticky="nwe")
                self.info.grid(row=1, column=0, sticky="swe")
                self.rec.grid(row=0, column=2, rowspan=2, sticky="nsew")
                self.status.configure(justify="left", anchor="w")
                self.hint.configure(anchor="w")
        self.button.set_scale(lay.scale * self.ui)
        self.timer.set_scale(lay.scale * self.ui)
        self.meter.set_scale(lay.scale * self.ui)
        info_w = self.px(lay.left_width if lay.mode == "wide" else width / self.ui) - self.px(44)
        self.status.configure(wraplength=max(200, info_w))
        self._layout = lay
        return lay

    # --- menu / settings -----------------------------------------------------------
    def _build_menu(self):
        p = PALETTE
        m = tk.Menu(
            self.root,
            tearoff=False,
            bg=p["field"],
            fg=p["text"],
            activebackground=p["unlit"],
            activeforeground=p["text"],
            selectcolor=p["green"],
            font=(FONT, 10),
        )
        m.add_command(label="Open meetings folder", command=self.open_folder)
        m.add_command(label="Choose meetings folder…", command=self.choose_folder)
        m.add_separator()
        self.lang_var = tk.StringVar(value=self.settings.language)
        for code, label in LANGUAGES.items():
            m.add_radiobutton(label=f"Language: {label}", variable=self.lang_var, value=code, command=self.on_model_change)
        m.add_separator()
        self.size_var = tk.StringVar(value=self.settings.model_size)
        for size in MODEL_SIZES:
            note = {"small": " (fast)", "medium": "", "large": " (best, slow on laptops)"}[size]
            m.add_radiobutton(label=f"Model: {size}{note}", variable=self.size_var, value=size, command=self.on_model_change)
        self.settings_menu = m

    def _refresh_mics(self):
        names = [DEFAULT_MIC] + list_input_devices()
        self.mic_box["values"] = names
        want = self.settings.device_name
        self.mic_var.set(want if want in names else DEFAULT_MIC)

    def open_folder(self):
        self.settings.meetings_dir.mkdir(parents=True, exist_ok=True)
        os.startfile(self.settings.meetings_dir)  # noqa: S606 - Windows only, user-initiated

    def choose_folder(self):
        d = filedialog.askdirectory(initialdir=str(self.settings.meetings_dir), title="Meetings folder")
        if d:
            self.settings.meetings_dir = Path(d)
            save_settings(self.settings)
            self.set_status(f"Meetings will be saved in {d}")

    def on_model_change(self):
        if self.session and self.session.state in ("recording", "finishing"):
            self.lang_var.set(self.settings.language)
            self.size_var.set(self.settings.model_size)
            messagebox.showinfo("Meeting Assistant", "Change this after the recording has finished.")
            return
        self.settings.language = self.lang_var.get()
        self.settings.model_size = self.size_var.get()
        save_settings(self.settings)
        self._load_model_async()

    # --- model ----------------------------------------------------------------------
    def _load_model_async(self):
        self.transcriber = WhisperTranscriber(
            self.settings.model_size, self.settings.language, on_progress=lambda msg: self.set_status_threadsafe(msg)
        )
        t = self.transcriber

        def load():
            try:
                t.load()
            except Exception as e:
                self.set_status_threadsafe(f"Could not load the speech model: {e}", error=True)

        threading.Thread(target=load, name="model-loader", daemon=True).start()

    # --- recording --------------------------------------------------------------------
    def toggle(self):
        if self.session and self.session.state == "recording":
            self.stop()
        elif not self.session or self.session.state == "done":
            self.start()

    def start(self):
        mic = self.mic_var.get()
        self.settings.device_name = None if mic == DEFAULT_MIC else mic
        save_settings(self.settings)
        self.session = RecordingSession(
            self.settings, MicSource(self.settings.device_name), self.transcriber, model_name=self.transcriber.model_name
        )
        try:
            self.session.start(self.title_var.get())
        except Exception as e:
            messagebox.showerror("Meeting Assistant", f"Could not start recording:\n{e}")
            self.session = None
            return
        self._quiet_since = None
        self._status_override = None
        self._done_shown = False
        self.title_entry.state(["disabled"])
        self.mic_box.state(["disabled"])
        self.button.set_state("recording")

    def stop(self):
        s = self.session
        self.button.set_state("busy")
        threading.Thread(target=s.stop, name="stopper", daemon=True).start()

    # --- polling ----------------------------------------------------------------------
    def _tick(self):
        while True:
            try:
                text, error = self._ui_queue.get_nowait()
            except queue.Empty:
                break
            self.set_status(text, error)
        if self._closing:
            if self.session.state == "done":
                self.root.destroy()
                return
            self.timer.set("Saving…", False)
            self.root.after(150, self._tick)
            return
        s = self.session
        if s is not None:
            if s.state == "recording":
                self.timer.set(format_timestamp(s.elapsed_s), True)
                self.meter.set_level(s.level)
                self._check_warnings(s)
            elif s.state == "finishing":
                self.timer.set("Finishing…", False)
                self.meter.set_level(0)
                self.button.set_state("busy")
                self.set_status(f"Transcribing the last part… {s.pending_chunks} part(s) left")
            elif s.state == "done" and not self._done_shown:
                self._done_shown = True
                self._finished(s)
            if s.state == "recording" and not self._status_override:
                until = s.transcribed_until_s
                self.set_status(
                    f"Transcribed up to {format_timestamp(until)}" if until else "Transcription starts after ~20 s"
                )
        self.root.after(150, self._tick)

    def _finished(self, s: RecordingSession):
        m = s.meeting
        self.timer.set("Ready", False)
        self.meter.set_level(0)
        self.button.set_state("idle")
        self.title_entry.state(["!disabled"])
        self.mic_box.state(["!disabled"])
        self.title_var.set("")
        if m.status == "ready":
            msg = f"Saved: {m.id}"
            if m.error:
                msg += f"\n⚠ {m.error}"
            self.set_status(msg, error=bool(m.error))
        else:
            self.set_status(f"Saved audio, but transcription failed: {m.error}", error=True)

    def _check_warnings(self, s: RecordingSession):
        if s.level < 0.002:
            self._quiet_since = self._quiet_since or time.monotonic()
        else:
            self._quiet_since = None
            if self._status_override and self._status_override[0] == "quiet":
                self._status_override = None
        if self._quiet_since and time.monotonic() - self._quiet_since > SILENT_WARN_S:
            self._status_override = ("quiet", "No sound for a minute. Is the right microphone selected?")
        try:
            if shutil.disk_usage(self.settings.meetings_dir).free < LOW_DISK_BYTES:
                self._status_override = ("disk", "Disk space is almost full. Stop soon to keep the recording safe.")
        except OSError:
            pass
        if self._status_override:
            self.set_status(self._status_override[1], error=True)

    # --- status ------------------------------------------------------------------------
    def set_status(self, text: str, error: bool = False):
        self.status.config(text=text, style="Error.TLabel" if error else "Status.TLabel")

    def set_status_threadsafe(self, text: str, error: bool = False):
        # Never touch Tk from other threads (it can deadlock); _tick shows these.
        self._ui_queue.put((text, error))

    # --- recovery / close ----------------------------------------------------------------
    def _offer_recovery(self):
        for m in find_recoverable(self.settings.meetings_dir):
            what = "could not be transcribed" if m.status == "failed" else "was interrupted"
            if messagebox.askyesno("Meeting Assistant", f"A meeting {what}:\n\n{m.id}\n\nTranscribe it now?"):
                self.set_status(f"Transcribing {m.id}…")
                t = self.transcriber

                def run(m=m):
                    r = recover(m, t)
                    self.set_status_threadsafe(f"Recovered: {r.id} ({r.status})", error=r.status != "ready")

                threading.Thread(target=run, name="recover", daemon=True).start()

    def _save_geometry(self):
        try:
            if self.root.state() == "normal":
                self.settings.window_geometry = self.root.geometry()
                save_settings(self.settings)
        except (tk.TclError, OSError):
            pass

    def on_close(self):
        s = self.session
        if s and s.state in ("recording", "finishing"):
            if not messagebox.askyesno("Meeting Assistant", "Stop the recording and close?\n\nThe meeting will be saved."):
                return
            # Stop on a worker thread and keep the window responsive; _tick closes it
            # once the transcript is saved.
            self._save_geometry()
            self._closing = True
            self.button.set_state("busy")
            if s.state == "recording":
                threading.Thread(target=s.stop, name="stopper", daemon=True).start()
            return
        self._save_geometry()
        self.root.destroy()


def _desktop_bounds(root: tk.Tk) -> tuple[int, int, tuple[int, int]]:
    """Width, height and origin of the whole desktop (all monitors on Windows)."""
    try:
        import ctypes

        m = ctypes.windll.user32.GetSystemMetrics  # SM_X/Y/CX/CYVIRTUALSCREEN
        w, h = m(78), m(79)
        if w > 0 and h > 0:
            return w, h, (m(76), m(77))
    except Exception:
        pass
    return root.winfo_screenwidth(), root.winfo_screenheight(), (0, 0)


def _enable_sharp_scaling() -> None:
    """Tell Windows we handle display scaling, so it stops bitmap-stretching (blurring) the window."""
    try:
        import ctypes

        ctypes.windll.shcore.SetProcessDpiAwareness(1)  # system DPI aware
    except Exception:
        pass


def main() -> None:
    _enable_sharp_scaling()
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
