"""Cut a continuous mono audio stream into ~20-45 s chunks, preferably at pauses."""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

FRAME_S = 0.03


@dataclass(frozen=True)
class Chunk:
    start_sample: int
    audio: np.ndarray  # float32, mono

    def __eq__(self, other):  # numpy arrays need array_equal, not ==
        return (
            isinstance(other, Chunk)
            and self.start_sample == other.start_sample
            and np.array_equal(self.audio, other.audio)
        )


class Chunker:
    def __init__(self, sample_rate: int = 16000, min_s: float = 20.0, max_s: float = 45.0, silence_s: float = 0.5):
        self.sr = sample_rate
        self._frame = int(round(FRAME_S * sample_rate))
        self._min = int(min_s * sample_rate)
        self._max = int(max_s * sample_rate)
        # A cut point needs `half` silent frames on each side.
        self._half = max(1, int(silence_s / 2 / FRAME_S))
        self._buf = np.zeros(0, np.float32)
        self._offset = 0

    def feed(self, samples: np.ndarray) -> list[Chunk]:
        self._buf = np.concatenate([self._buf, np.asarray(samples, np.float32).reshape(-1)])
        out = []
        while (cut := self._find_cut()) is not None:
            out.append(Chunk(self._offset, self._buf[:cut].copy()))
            self._offset += cut
            self._buf = self._buf[cut:]
        return out

    def flush(self) -> Chunk | None:
        if len(self._buf) == 0:
            return None
        ch = Chunk(self._offset, self._buf.copy())
        self._offset += len(self._buf)
        self._buf = np.zeros(0, np.float32)
        return ch

    def _find_cut(self) -> int | None:
        n = len(self._buf)
        if n < self._min:
            return None
        F, half = self._frame, self._half
        nf = min(n, self._max) // F
        frames = self._buf[: nf * F].reshape(nf, F)
        rms = np.sqrt(np.mean(frames.astype(np.float64) ** 2, axis=1))
        # Silent = well below typical speech level and near the noise floor.
        thr = max(0.01, min(2 * np.percentile(rms, 10), 0.1 * np.percentile(rms, 90)))
        silent = (rms < thr).astype(np.int32)
        csum = np.concatenate([[0], np.cumsum(silent)])
        first = max(half, math.ceil(self._min / F))
        last = min(nf - half, self._max // F)
        for i in range(first, last + 1):
            if csum[i + half] - csum[i - half] == 2 * half:
                return i * F
        if n >= self._max:
            return self._max
        return None
