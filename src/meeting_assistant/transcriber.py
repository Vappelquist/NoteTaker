"""Speech-to-text with faster-whisper + KB-Whisper, and a background worker for chunks."""

from __future__ import annotations

import queue
import threading
from typing import Callable, Protocol

import numpy as np

from .chunker import Chunk
from .transcript import Segment, TranscriptWriter

# Swedish uses KB-Whisper (KBLab, Swedish-tuned). KBLab publishes CTranslate2 weights
# (model.bin + vocabulary.json) at the root of each repo, so faster-whisper loads
# "KBLab/kb-whisper-<size>" directly and downloads only the files it needs.
# KB-Whisper turns English speech into Swedish text (and can loop), so English and
# auto-detect use the standard multilingual Whisper models instead.
MODEL_SIZES = ("small", "medium", "large")
_STANDARD = {"small": "small", "medium": "medium", "large": "large-v3"}


def model_repo(model_size: str, language: str) -> str:
    if model_size not in MODEL_SIZES:
        raise ValueError(f"unknown model size {model_size!r}; choose one of {MODEL_SIZES}")
    if language == "sv":
        return f"KBLab/kb-whisper-{model_size}"
    return f"Systran/faster-whisper-{_STANDARD[model_size]}"


# None = not tried yet in this process; False = tried and failed (do not retry).
_cuda_usable: bool | None = None


class Transcriber(Protocol):
    def transcribe(self, audio: np.ndarray) -> list[Segment]: ...


class WhisperTranscriber:
    def __init__(self, model_size: str, language: str, on_progress: Callable[[str], None] | None = None):
        self.repo = model_repo(model_size, language)
        self.model_size = model_size
        self.language = None if language == "auto" else language
        self._on_progress = on_progress or (lambda msg: None)
        self._model = None
        self._lock = threading.Lock()
        self.device = "cpu"

    @property
    def model_name(self) -> str:
        return self.repo.split("/")[-1]

    def load(self) -> None:
        """Load (and on first use, download) the model. Safe to call more than once.

        on_progress is always called without holding the lock: the GUI forwards it
        to the Tk thread, which may itself be waiting on a transcription.
        """
        if self._model is not None:
            return
        self._on_progress(f"Loading speech model ({self.model_name})… first time downloads it")
        with self._lock:
            if self._model is None:
                self._load_locked()
        self._on_progress(f"Speech model ready ({self.model_name}, {self.device})")

    def _load_locked(self) -> None:
        import ctranslate2
        from faster_whisper import WhisperModel

        repo = self.repo
        global _cuda_usable
        if _cuda_usable is not False and ctranslate2.get_cuda_device_count() > 0:
            try:
                model = WhisperModel(repo, device="cuda", compute_type="float16")
                # CUDA libraries (cuBLAS/cuDNN) are loaded lazily on the first
                # encode, so run one tiny real pass before trusting the GPU.
                segs, _ = model.transcribe(
                    np.zeros(16000, np.float32), vad_filter=False, language="sv", max_new_tokens=1
                )
                list(segs)
                self._model = model
                self.device = "cuda"
                _cuda_usable = True
            except Exception:  # CUDA libraries missing or broken: fall back to CPU
                # Never retry in this process: a second attempt after a failed
                # cuBLAS load hangs inside ctranslate2 (seen on Windows).
                _cuda_usable = False
                self._model = None
        if self._model is None:
            self._model = WhisperModel(repo, device="cpu", compute_type="int8")
            self.device = "cpu"

    def transcribe(self, audio: np.ndarray) -> list[Segment]:
        self.load()
        segments, _info = self._model.transcribe(
            np.asarray(audio, np.float32),
            language=self.language,
            vad_filter=True,  # skips silence; stops Whisper inventing text in quiet parts
            beam_size=5,
            condition_on_previous_text=False,
            repetition_penalty=1.1,  # guards against "&&&&..." loops seen in testing
        )
        return [Segment(s.start, s.end, s.text) for s in segments]


_STOP = object()


class TranscriptionWorker:
    """Transcribes queued chunks one at a time on a background thread."""

    def __init__(self, transcriber: Transcriber, writer: TranscriptWriter, sample_rate: int = 16000):
        self._transcriber = transcriber
        self._writer = writer
        self._sr = sample_rate
        self._queue: queue.Queue = queue.Queue()
        self._lock = threading.Lock()
        self._pending = 0
        self._until = 0.0
        self.errors: list[str] = []
        self.chunks_done = 0
        self.chunks_failed = 0
        self._thread = threading.Thread(target=self._run, name="transcription-worker", daemon=True)
        self._thread.start()

    @property
    def pending(self) -> int:
        with self._lock:
            return self._pending

    @property
    def transcribed_until_s(self) -> float:
        with self._lock:
            return self._until

    def submit(self, chunk: Chunk) -> None:
        with self._lock:
            self._pending += 1
        self._queue.put(chunk)

    def finish(self, timeout: float | None = None) -> None:
        self._queue.put(_STOP)
        self._thread.join(timeout)

    def _run(self) -> None:
        while True:
            item = self._queue.get()
            if item is _STOP:
                return
            chunk: Chunk = item
            offset = chunk.start_sample / self._sr
            try:
                segs = self._transcriber.transcribe(chunk.audio)
                self._writer.append([Segment(s.start + offset, s.end + offset, s.text) for s in segs])
            except Exception as e:  # keep going: one bad chunk must not lose the meeting
                with self._lock:
                    self.errors.append(f"{type(e).__name__}: {e}")
                    self.chunks_failed += 1
            with self._lock:
                self._pending -= 1
                self.chunks_done += 1
                self._until = max(self._until, (chunk.start_sample + len(chunk.audio)) / self._sr)
