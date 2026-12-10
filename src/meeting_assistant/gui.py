"""The recorder window. All logic lives in RecordingSession; this only displays and polls it."""

from __future__ import annotations

import os
import queue
import shutil
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from .config import Settings, load_settings, save_settings
from .recorder import MicSource, list_input_devices
from .session import RecordingSession, recover
from .store import find_recoverable
from .transcriber import MODEL_SIZES, WhisperTranscriber
from .transcript import format_timestamp

DEFAULT_MIC = "(system default)"
LANGUAGES = {"sv": "Swedish", "en": "English", "auto": "Auto-detect (mixed)"}
SILENT_WARN_S = 60
LOW_DISK_BYTES = 500 * 1024 * 1024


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

        root.title("Meeting Assistant")
        root.resizable(False, False)
        root.protocol("WM_DELETE_WINDOW", self.on_close)
        self._build_menu()

        f = ttk.Frame(root, padding=14)
        f.grid()
        ttk.Label(f, text="Title:").grid(row=0, column=0, sticky="w")
        self.title_var = tk.StringVar()
        self.title_entry = ttk.Entry(f, textvariable=self.title_var, width=34)
        self.title_entry.grid(row=0, column=1, columnspan=2, sticky="we", pady=2)

        ttk.Label(f, text="Mic:").grid(row=1, column=0, sticky="w")
        self.mic_var = tk.StringVar()
        self.mic_box = ttk.Combobox(f, textvariable=self.mic_var, state="readonly", width=32)
        self.mic_box.grid(row=1, column=1, columnspan=2, sticky="we", pady=2)
        self.mic_box.bind("<Button-1>", lambda e: self._refresh_mics())
        self._refresh_mics()

        self.rec_label = ttk.Label(f, text="Ready", font=("Segoe UI", 16, "bold"))
        self.rec_label.grid(row=2, column=0, columnspan=2, sticky="w", pady=(12, 4))
        self.meter = tk.Canvas(f, width=110, height=14, highlightthickness=1, highlightbackground="#bbb")
        self.meter.grid(row=2, column=2, sticky="e", pady=(12, 4))
        self.meter_bar = self.meter.create_rectangle(0, 0, 0, 14, fill="#3a3", width=0)

        self.button = ttk.Button(f, text="Start recording", command=self.toggle)
        self.button.grid(row=3, column=0, columnspan=3, sticky="we", ipady=6, pady=4)
        ttk.Label(f, text="Keep the laptop lid open while recording.", foreground="#666").grid(
            row=4, column=0, columnspan=3, sticky="w"
        )
        self.status = ttk.Label(f, text="", wraplength=300, justify="left")
        self.status.grid(row=5, column=0, columnspan=3, sticky="w", pady=(6, 0))

        self._load_model_async()
        root.after(300, self._offer_recovery)
        root.after(200, self._tick)

    # --- menu / settings -----------------------------------------------------------
    def _build_menu(self):
        bar = tk.Menu(self.root)
        m = tk.Menu(bar, tearoff=False)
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
        bar.add_cascade(label="Settings", menu=m)
        self.root.config(menu=bar)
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
            from pathlib import Path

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
        self.button.config(text="Stop")

    def stop(self):
        s = self.session
        self.button.state(["disabled"])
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
            self.rec_label.config(text="Saving… (finishing the transcript)")
            self.root.after(200, self._tick)
            return
        s = self.session
        if s is not None:
            if s.state == "recording":
                self.rec_label.config(text=f"● REC  {format_timestamp(s.elapsed_s)}", foreground="#c00")
                self._draw_level(s.level)
                self._check_warnings(s)
            elif s.state == "finishing":
                self.rec_label.config(text="Finishing…", foreground="#000")
                self._draw_level(0)
                self.set_status(f"Transcribing the last part… {s.pending_chunks} part(s) left")
            elif s.state == "done" and not self._done_shown:
                self._done_shown = True
                self._finished(s)
            if s.state == "recording" and not self._status_override:
                until = s.transcribed_until_s
                self.set_status(
                    f"Transcribed up to {format_timestamp(until)}" if until else "Transcription starts after ~20 s"
                )
        self.root.after(200, self._tick)

    def _finished(self, s: RecordingSession):
        m = s.meeting
        self.rec_label.config(text="Ready", foreground="#000")
        self.button.config(text="Start recording")
        self.button.state(["!disabled"])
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

    def _draw_level(self, level: float):
        w = int(110 * min(1.0, level * 4))  # speech RMS is ~0.05-0.25
        self.meter.coords(self.meter_bar, 0, 0, w, 14)

    def _check_warnings(self, s: RecordingSession):
        import time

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
        self.status.config(text=text, foreground="#c00" if error else "#333")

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

    def on_close(self):
        s = self.session
        if s and s.state in ("recording", "finishing"):
            if not messagebox.askyesno("Meeting Assistant", "Stop the recording and close?\n\nThe meeting will be saved."):
                return
            # Stop on a worker thread and keep the window responsive; _tick closes it
            # once the transcript is saved.
            self._closing = True
            self.button.state(["disabled"])
            if s.state == "recording":
                threading.Thread(target=s.stop, name="stopper", daemon=True).start()
            return
        self.root.destroy()


def main() -> None:
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
