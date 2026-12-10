"""Microphone input (sounddevice/PortAudio) and Windows keep-awake."""

from __future__ import annotations

import sys
import threading
import time
from typing import Callable, Protocol

import numpy as np

SAMPLE_RATE = 16000


class AudioSource(Protocol):
    def start(self, callback: Callable[[np.ndarray], None], on_error: Callable[[str], None]) -> None: ...

    def stop(self) -> None: ...


def _input_devices() -> list[tuple[int, str]]:
    import sounddevice as sd

    default_api = sd.default.hostapi if isinstance(sd.default.hostapi, int) else 0
    out, seen = [], set()
    for i, d in enumerate(sd.query_devices()):
        if d["max_input_channels"] > 0 and d["hostapi"] == default_api and d["name"] not in seen:
            seen.add(d["name"])
            out.append((i, d["name"]))
    return out


def list_input_devices() -> list[str]:
    try:
        return [name for _, name in _input_devices()]
    except Exception:
        return []


class MicSource:
    """Records mono float32 at 16 kHz from a named input device (None = system default)."""

    STALL_S = 3.0  # no audio for this long while running = treat the mic as gone

    def __init__(self, device_name: str | None):
        self.device_name = device_name
        self._stream = None
        self._watchdog: threading.Thread | None = None
        self._stopping = threading.Event()
        self._last_block = 0.0

    def start(self, callback, on_error) -> None:
        import sounddevice as sd

        device = None
        if self.device_name:
            device = next((i for i, n in _input_devices() if n == self.device_name), None)

        def cb(indata, frames, time_info, status):
            self._last_block = time.monotonic()
            callback(indata[:, 0].copy())

        self._stopping.clear()
        self._stream = sd.InputStream(
            samplerate=SAMPLE_RATE, channels=1, dtype="float32", device=device, blocksize=SAMPLE_RATE // 10, callback=cb
        )
        self._last_block = time.monotonic()
        self._stream.start()

        def watch():
            while not self._stopping.wait(0.5):
                stalled = time.monotonic() - self._last_block > self.STALL_S
                if not self._stream.active or stalled:
                    on_error("The microphone stopped sending audio (unplugged?). Recording was stopped and saved.")
                    return

        self._watchdog = threading.Thread(target=watch, name="mic-watchdog", daemon=True)
        self._watchdog.start()

    def stop(self) -> None:
        self._stopping.set()
        if self._stream is not None:
            try:
                self._stream.stop()
                self._stream.close()
            except Exception:
                pass
            self._stream = None
        if self._watchdog and self._watchdog is not threading.current_thread():
            self._watchdog.join(2)


def keep_awake(on: bool) -> None:
    """Stop Windows from sleeping while recording (the display may still turn off)."""
    if sys.platform != "win32":
        return
    import ctypes

    ES_CONTINUOUS, ES_SYSTEM_REQUIRED = 0x80000000, 0x00000001
    flags = ES_CONTINUOUS | (ES_SYSTEM_REQUIRED if on else 0)
    ctypes.windll.kernel32.SetThreadExecutionState(flags)
