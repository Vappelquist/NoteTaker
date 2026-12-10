"""Regression tests for findings from the final review."""

import os
import queue
import threading
import time
from datetime import datetime

import numpy as np
import soundfile as sf

from audio_helpers import SR, speechlike
from fakes import FakeTranscriber
from meeting_assistant import fileutil, session, store
from meeting_assistant.config import Settings
from meeting_assistant.session import RecordingSession
from meeting_assistant.store import create_meeting, find_recoverable, update_meeting
from meeting_assistant.transcript import Segment, TranscriptWriter
from test_session import FakeSource, wait_until

T = datetime(2026, 12, 10, 14, 0)


# I1 -------------------------------------------------------------------------------
def _flaky_replace(monkeypatch, failures):
    real = os.replace
    left = {"n": failures}

    def flaky(src, dst):
        if left["n"] > 0:
            left["n"] -= 1
            raise PermissionError(5, "Access is denied (file held open by OneDrive)")
        return real(src, dst)

    monkeypatch.setattr(fileutil.os, "replace", flaky)


def test_transcript_append_retries_when_file_is_held_open(tmp_path, monkeypatch):
    _flaky_replace(monkeypatch, 3)
    w = TranscriptWriter(tmp_path)
    w.append([Segment(1, 2, "hej")])
    assert (tmp_path / "transcript.md").read_text("utf-8") == "[00:00:01] hej\n"


def test_meeting_json_write_retries_when_file_is_held_open(tmp_path, monkeypatch):
    m = create_meeting(tmp_path, "A", T, "sv", "x")
    _flaky_replace(monkeypatch, 3)
    assert update_meeting(m, status="ready").status == "ready"
    assert store.load_meeting(m.path).status == "ready"


def test_stop_always_reaches_done_even_if_saving_metadata_fails(tmp_path, monkeypatch):
    s = RecordingSession(Settings(meetings_dir=tmp_path), FakeSource(speechlike(3)), FakeTranscriber())
    s.start("X")
    wait_until(lambda: s.elapsed_s >= 3)

    def boom(*a, **k):
        raise OSError("disk went away")

    monkeypatch.setattr(session, "update_meeting", boom)
    s.stop()
    assert s.state == "done" and s.error and "disk went away" in s.error


# I2 -------------------------------------------------------------------------------
def test_keep_awake_on_and_off_happen_on_the_same_thread(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(session, "keep_awake", lambda on: calls.append((on, threading.get_ident())))
    s = RecordingSession(Settings(meetings_dir=tmp_path), FakeSource(speechlike(2)), FakeTranscriber())
    s.start("X")
    wait_until(lambda: s.elapsed_s >= 2)
    threading.Thread(target=s.stop).start()  # GUI stops from a worker thread
    wait_until(lambda: s.state == "done")
    wait_until(lambda: len(calls) == 2)
    (on1, t1), (on2, t2) = calls
    assert (on1, on2) == (True, False) and t1 == t2


# I3 -------------------------------------------------------------------------------
def test_model_progress_callback_runs_without_the_model_lock(monkeypatch):
    import ctranslate2
    import faster_whisper

    from meeting_assistant.transcriber import WhisperTranscriber

    class FakeModel:
        def __init__(self, *a, **k):
            pass

    monkeypatch.setattr(faster_whisper, "WhisperModel", FakeModel)
    monkeypatch.setattr(ctranslate2, "get_cuda_device_count", lambda: 0)
    held = []
    t = WhisperTranscriber("small", "sv", on_progress=lambda msg: held.append(t._lock.locked()))
    t.load()
    assert held and not any(held)


def test_gui_status_from_threads_goes_through_queue():
    from meeting_assistant.gui import App

    app = App.__new__(App)  # no Tk needed: posting must not touch widgets
    app._ui_queue = queue.Queue()
    th = threading.Thread(target=app.set_status_threadsafe, args=("loading", False))
    th.start()
    th.join()
    assert app._ui_queue.get_nowait() == ("loading", False)


# I4 -------------------------------------------------------------------------------
def test_failed_meeting_with_audio_is_recoverable(tmp_path):
    a = create_meeting(tmp_path, "NoModel", T, "sv", "x")
    sf.write(str(a.path / "audio.wav"), speechlike(5), SR, subtype="PCM_16")
    update_meeting(a, status="failed", error="Transcription failed: no model")
    b = create_meeting(tmp_path, "NoAudio", T, "sv", "x")
    update_meeting(b, status="failed", error="mic")
    c = create_meeting(tmp_path, "Live", T, "sv", "x")  # still recording
    assert sorted(m.title for m in find_recoverable(tmp_path)) == ["Live", "NoModel"]
