"""Test doubles shared by the worker and session tests."""

import threading
import time

import numpy as np

from meeting_assistant.transcript import Segment


class FakeTranscriber:
    """Returns one segment per call: chunk0, chunk1, ... at 0.5-1.5 s within the chunk."""

    def __init__(self, delay: float = 0.0):
        self.calls: list[np.ndarray] = []
        self.delay = delay
        self._lock = threading.Lock()

    def transcribe(self, audio):
        time.sleep(self.delay)
        with self._lock:
            n = len(self.calls)
            self.calls.append(audio)
        return [Segment(0.5, 1.5, f"chunk{n}")]


class FailingOnceTranscriber(FakeTranscriber):
    def transcribe(self, audio):
        if not self.calls:
            self.calls.append(audio)
            raise RuntimeError("model exploded")
        return super().transcribe(audio)


class EmptyTranscriber:
    def transcribe(self, audio):
        return []


class AlwaysFailingTranscriber:
    def transcribe(self, audio):
        raise RuntimeError("no model")
