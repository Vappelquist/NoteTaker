import threading
import time
from datetime import datetime

import numpy as np
import pytest
import soundfile as sf

from audio_helpers import SR, speechlike
from fakes import AlwaysFailingTranscriber, EmptyTranscriber, FakeTranscriber
from meeting_assistant.config import Settings
from meeting_assistant.session import RecordingSession, recover
from meeting_assistant.store import create_meeting, load_meeting
from meeting_assistant.transcript import Segment, TranscriptWriter


class FakeSource:
    """Pushes `data` in 0.1 s blocks from a thread, as fast as possible (or paced)."""

    def __init__(self, data: np.ndarray, fail_at_s: float | None = None, pace: float = 0.0):
        self.data, self.fail_at_s, self.pace = data, fail_at_s, pace
        self._stop = threading.Event()
        self._thread = None

    def start(self, callback, on_error):
        def run():
            block = SR // 10
            for i in range(0, len(self.data), block):
                if self._stop.is_set():
                    return
                if self.fail_at_s is not None and i >= self.fail_at_s * SR:
                    on_error("Microphone disconnected")
                    return
                callback(self.data[i : i + block])
                if self.pace:
                    time.sleep(self.pace)
            # after the data runs out, the "mic" just stays quiet until stopped
            self._stop.wait()

        self._thread = threading.Thread(target=run, daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        if self._thread and self._thread is not threading.current_thread():
            self._thread.join(5)


def wait_until(cond, timeout=20.0):
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return
        time.sleep(0.02)
    raise AssertionError("condition not reached")


def make(tmp_path, source, transcriber):
    return RecordingSession(Settings(meetings_dir=tmp_path), source, transcriber, model_name="test-model")


def test_full_session_creates_ready_meeting(tmp_path):
    s = make(tmp_path, FakeSource(speechlike(70)), FakeTranscriber())
    m = s.start("Budget")
    assert s.state == "recording" and m.title == "Budget"
    wait_until(lambda: s.elapsed_s >= 70)
    m = s.stop()
    assert s.state == "done" and m.status == "ready" and 69 <= m.duration_s <= 71
    assert sf.info(str(m.path / "audio.wav")).duration == pytest.approx(70, abs=0.2)
    assert len(TranscriptWriter(m.path).segments) >= 2
    assert load_meeting(m.path).status == "ready"


def test_silent_meeting_ends_ready(tmp_path):
    s = make(tmp_path, FakeSource(np.zeros(SR * 30, np.float32)), EmptyTranscriber())
    s.start(None)
    wait_until(lambda: s.elapsed_s >= 30)
    m = s.stop()
    assert m.status == "ready" and (m.path / "transcript.md").exists()


def test_audio_source_error_stops_cleanly(tmp_path):
    s = make(tmp_path, FakeSource(speechlike(60), fail_at_s=10), FakeTranscriber())
    s.start("X")
    wait_until(lambda: s.state == "done")
    m = load_meeting(s.meeting.path)
    assert s.error and "disconnected" in s.error
    assert m.status == "ready" and sf.info(str(m.path / "audio.wav")).duration >= 9.5
    assert TranscriptWriter(m.path).segments


def test_wav_readable_while_recording(tmp_path):
    s = make(tmp_path, FakeSource(speechlike(20), pace=0.0), FakeTranscriber())
    m = s.start("X")
    wait_until(lambda: s.elapsed_s >= 12)
    time.sleep(0.1)
    assert sf.info(str(m.path / "audio.wav")).duration >= 5  # flushed, valid header
    s.stop()


def test_level_reflects_last_block(tmp_path):
    s = make(tmp_path, FakeSource(speechlike(3)), FakeTranscriber())
    s.start("X")
    wait_until(lambda: s.elapsed_s >= 1)
    assert 0.0 <= s.level <= 1.0
    s.stop()


def test_all_chunks_failing_marks_meeting_failed(tmp_path):
    s = make(tmp_path, FakeSource(speechlike(30)), AlwaysFailingTranscriber())
    s.start("X")
    wait_until(lambda: s.elapsed_s >= 30)
    m = s.stop()
    assert m.status == "failed" and m.error and (m.path / "audio.wav").exists()


def test_stop_twice_is_harmless(tmp_path):
    s = make(tmp_path, FakeSource(speechlike(5)), FakeTranscriber())
    s.start("X")
    wait_until(lambda: s.elapsed_s >= 5)
    a = s.stop()
    b = s.stop()
    assert a.id == b.id and b.status == "ready"


def test_recover_unfinished_meeting(tmp_path):
    m = create_meeting(tmp_path, "Crashed", datetime.now(), "sv", "x")
    sf.write(str(m.path / "audio.wav"), speechlike(50), SR, subtype="PCM_16")
    TranscriptWriter(m.path).append([Segment(0.5, 1.5, "early")])
    t = FakeTranscriber()
    r = recover(m, t)
    assert r.status == "ready" and r.duration_s == pytest.approx(50, abs=0.1)
    assert len(TranscriptWriter(m.path).segments) > 1
    # only audio after the last transcribed segment is redone
    assert sum(len(a) for a in t.calls) < 50 * SR


def test_recover_without_audio_marks_failed(tmp_path):
    m = create_meeting(tmp_path, "Empty", datetime.now(), "sv", "x")
    r = recover(m, FakeTranscriber())
    assert r.status == "failed" and r.error
