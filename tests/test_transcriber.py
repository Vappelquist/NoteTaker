from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

from fakes import FailingOnceTranscriber, FakeTranscriber
from meeting_assistant.chunker import Chunk
from meeting_assistant.transcriber import TranscriptionWorker, WhisperTranscriber, model_repo
from meeting_assistant.transcript import TranscriptWriter

z = np.zeros(16000, np.float32)


def test_worker_offsets_segments_by_chunk_start(tmp_path):
    w = TranscriptWriter(tmp_path)
    worker = TranscriptionWorker(FakeTranscriber(), w)
    worker.submit(Chunk(0, z))
    worker.submit(Chunk(16000 * 60, z))
    worker.finish(timeout=5)
    assert [(s.start, s.text) for s in w.segments] == [(0.5, "chunk0"), (60.5, "chunk1")]
    assert worker.transcribed_until_s == 61.0 and worker.pending == 0


def test_worker_survives_transcriber_error(tmp_path):
    w = TranscriptWriter(tmp_path)
    worker = TranscriptionWorker(FailingOnceTranscriber(), w)
    worker.submit(Chunk(0, z))
    worker.submit(Chunk(16000, z))
    worker.finish(timeout=5)
    assert len(worker.errors) == 1 and "model exploded" in worker.errors[0]
    assert len(w.segments) == 1
    assert worker.chunks_done == 2 and worker.chunks_failed == 1


def test_pending_counts_queued_chunks(tmp_path):
    worker = TranscriptionWorker(FakeTranscriber(delay=0.2), TranscriptWriter(tmp_path))
    for i in range(3):
        worker.submit(Chunk(i * 16000, z))
    assert worker.pending >= 2
    worker.finish(timeout=5)
    assert worker.pending == 0


def test_model_repo_by_language():
    # Swedish -> KB-Whisper (Swedish-tuned); it mangles English, so others use standard Whisper
    assert model_repo("small", "sv") == "KBLab/kb-whisper-small"
    assert model_repo("large", "sv") == "KBLab/kb-whisper-large"
    assert model_repo("small", "en") == "Systran/faster-whisper-small"
    assert model_repo("medium", "auto") == "Systran/faster-whisper-medium"
    assert model_repo("large", "auto") == "Systran/faster-whisper-large-v3"


def test_unknown_model_size_rejected():
    with pytest.raises(ValueError):
        WhisperTranscriber("gigantic", "sv")


@pytest.mark.slow
def test_real_model_transcribes_sample():
    audio, sr = sf.read(Path(__file__).parent / "data" / "en_sample.wav", dtype="float32")
    assert sr == 16000
    segs = WhisperTranscriber("small", "en").transcribe(audio)
    text = " ".join(s.text for s in segs).lower()
    assert "budget" in text and "engineers" in text


@pytest.mark.slow
def test_real_model_silence_gives_no_text():
    segs = WhisperTranscriber("small", "sv").transcribe(np.zeros(16000 * 20, np.float32))
    assert not any(s.text.strip() for s in segs)


@pytest.mark.slow
def test_swedish_model_does_not_loop_on_off_language_audio():
    import time

    audio, _ = sf.read(Path(__file__).parent / "data" / "en_sample.wav", dtype="float32")
    t = WhisperTranscriber("small", "sv")
    t.load()
    start = time.time()
    segs = t.transcribe(audio)
    assert time.time() - start < 30
    assert "&&&&" not in " ".join(s.text for s in segs)
