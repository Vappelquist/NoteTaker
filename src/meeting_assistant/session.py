"""One recording: mic -> audio.wav + chunker -> transcription worker -> transcript files."""

from __future__ import annotations

import threading
from datetime import datetime
from pathlib import Path

import numpy as np
import soundfile as sf

from .chunker import Chunk, Chunker
from .config import Settings
from .recorder import SAMPLE_RATE, AudioSource, keep_awake
from .store import Meeting, create_meeting, load_meeting, update_meeting
from .transcriber import Transcriber, TranscriptionWorker
from .transcript import TranscriptWriter

FLUSH_EVERY_S = 5


def _final_status(worker: TranscriptionWorker) -> tuple[str, str | None]:
    if worker.chunks_done and worker.chunks_failed == worker.chunks_done:
        return "failed", "Transcription failed: " + (worker.errors[-1] if worker.errors else "unknown error")
    if worker.chunks_failed:
        return "ready", f"{worker.chunks_failed} of {worker.chunks_done} parts could not be transcribed"
    return "ready", None


class RecordingSession:
    def __init__(
        self,
        settings: Settings,
        source: AudioSource,
        transcriber: Transcriber,
        model_name: str = "",
        sample_rate: int = SAMPLE_RATE,
    ):
        self.settings = settings
        self._source = source
        self._transcriber = transcriber
        self._model_name = model_name
        self._sr = sample_rate
        self._lock = threading.Lock()  # guards audio-path state
        self._stop_lock = threading.Lock()  # serialises stop()
        self.state = "idle"
        self.meeting: Meeting | None = None
        self.error: str | None = None
        self.level = 0.0
        self._samples = 0
        self._last_flush = 0
        self._wav: sf.SoundFile | None = None
        self._worker: TranscriptionWorker | None = None
        self._chunker: Chunker | None = None

    # --- read-only status for the UI -------------------------------------------
    @property
    def elapsed_s(self) -> float:
        return self._samples / self._sr

    @property
    def pending_chunks(self) -> int:
        return self._worker.pending if self._worker else 0

    @property
    def transcribed_until_s(self) -> float:
        return self._worker.transcribed_until_s if self._worker else 0.0

    # --- control -------------------------------------------------------------
    def start(self, title: str | None) -> Meeting:
        if self.state != "idle":
            raise RuntimeError("session already used")
        m = create_meeting(
            self.settings.meetings_dir, title, datetime.now(), self.settings.language, self._model_name
        )
        self.meeting = m
        self._wav = sf.SoundFile(
            str(m.path / "audio.wav"), mode="w", samplerate=self._sr, channels=1, subtype="PCM_16"
        )
        writer = TranscriptWriter(m.path)
        writer.append([])  # create empty transcript files right away
        self._worker = TranscriptionWorker(self._transcriber, writer, self._sr)
        self._chunker = Chunker(self._sr)
        self.state = "recording"
        self._start_keep_awake()
        try:
            self._source.start(self._on_audio, self._on_error)
        except Exception as e:
            self.error = f"Could not open the microphone: {e}"
            self.stop()
            raise
        return m

    def stop(self) -> Meeting:
        with self._stop_lock:
            if self.state in ("idle", "done"):
                return self.meeting
            self.state = "finishing"
            try:
                try:
                    self._source.stop()
                except Exception:
                    pass
                with self._lock:
                    rest = self._chunker.flush()
                    self._wav.close()
                if rest is not None:
                    self._worker.submit(rest)
                try:
                    self.meeting = update_meeting(self.meeting, status="transcribing", duration_s=self.elapsed_s)
                finally:
                    self._worker.finish()
                status, err = _final_status(self._worker)
                if self.error:
                    err = f"{self.error} {err or ''}".strip()
                self.meeting = update_meeting(self.meeting, status=status, error=err)
            except Exception as e:
                # Never leave the UI stuck on "Finishing…". The audio is on disk and
                # meeting.json still says recording/transcribing, so the next launch
                # offers to finish it.
                self.error = f"{self.error + ' ' if self.error else ''}Could not finish saving: {e}"
            finally:
                self._stop_keep_awake()
                self.state = "done"
            return self.meeting

    def _start_keep_awake(self) -> None:
        # SetThreadExecutionState is per-thread, so one thread both sets and clears it.
        self._awake_release = threading.Event()

        def hold():
            keep_awake(True)
            self._awake_release.wait()
            keep_awake(False)

        self._awake_thread = threading.Thread(target=hold, name="keep-awake", daemon=True)
        self._awake_thread.start()

    def _stop_keep_awake(self) -> None:
        if getattr(self, "_awake_thread", None):
            self._awake_release.set()
            self._awake_thread.join(2)
            self._awake_thread = None

    # --- callbacks from the audio source ---------------------------------------
    def _on_audio(self, block: np.ndarray) -> None:
        with self._lock:
            if self.state != "recording":
                return
            block = np.asarray(block, np.float32).reshape(-1)
            self._wav.write(block)
            self._samples += len(block)
            if self._samples - self._last_flush >= FLUSH_EVERY_S * self._sr:
                _flush_wav(self._wav)
                self._last_flush = self._samples
            self.level = float(min(1.0, np.sqrt(np.mean(block.astype(np.float64) ** 2)))) if len(block) else 0.0
            chunks = self._chunker.feed(block)
        for ch in chunks:
            self._worker.submit(ch)

    def _on_error(self, message: str) -> None:
        self.error = message
        # stop() joins the source's threads, so never run it on one of them
        threading.Thread(target=self.stop, name="stop-after-error", daemon=True).start()


def _flush_wav(wav: sf.SoundFile) -> None:
    """Write buffered audio and update the WAV header so the file is valid if we crash."""
    wav.flush()
    try:
        from soundfile import _snd  # libsndfile handle; header update is not exposed publicly

        SFC_UPDATE_HEADER_NOW = 0x1060
        _snd.sf_command(wav._file, SFC_UPDATE_HEADER_NOW, sf._ffi.NULL, 0)
    except Exception:
        pass


def _read_wav_tolerant(path: Path, sr: int) -> np.ndarray:
    """Read our PCM_16 mono WAV even if a crash left a stale header."""
    audio, _ = sf.read(str(path), dtype="float32", always_2d=False)
    raw_frames = (path.stat().st_size - 44) // 2
    if raw_frames - len(audio) > sr:  # header says much less than the file holds
        raw = np.fromfile(path, dtype="<i2", offset=44)
        audio = (raw.astype(np.float32) / 32768.0)
    return audio


def recover(meeting: Meeting, transcriber: Transcriber, sample_rate: int = SAMPLE_RATE) -> Meeting:
    """Finish an interrupted meeting: transcribe audio after the last transcribed segment."""
    wav = meeting.path / "audio.wav"
    if not wav.exists() or wav.stat().st_size <= 44:
        return update_meeting(meeting, status="failed", error="No audio was recorded for this meeting.")
    try:
        audio = _read_wav_tolerant(wav, sample_rate)
    except Exception as e:
        return update_meeting(meeting, status="failed", error=f"Could not read audio.wav: {e}")
    meeting = update_meeting(meeting, status="transcribing", duration_s=len(audio) / sample_rate)
    writer = TranscriptWriter(meeting.path)
    done_until = max((s.end for s in writer.segments), default=0.0)
    start = min(len(audio), int(done_until * sample_rate))
    worker = TranscriptionWorker(transcriber, writer, sample_rate)
    chunker = Chunker(sample_rate)
    pieces = chunker.feed(audio[start:])
    rest = chunker.flush()
    for ch in pieces + ([rest] if rest is not None else []):
        worker.submit(Chunk(start + ch.start_sample, ch.audio))
    worker.finish()
    status, err = _final_status(worker)
    return update_meeting(load_meeting(meeting.path), status=status, error=err)
