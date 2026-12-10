import numpy as np

from audio_helpers import SR, silence, tone
from meeting_assistant.chunker import Chunker


def test_cuts_at_pause_after_min():
    c = Chunker()
    out = c.feed(np.concatenate([tone(25), silence(1), tone(10)]))
    assert len(out) == 1 and 25.0 <= len(out[0].audio) / SR <= 26.0 and out[0].start_sample == 0


def test_no_cut_before_min():
    c = Chunker()
    assert c.feed(np.concatenate([tone(5), silence(1), tone(5)])) == []


def test_forced_cut_at_max_without_pause():
    out = Chunker().feed(tone(100))
    assert [len(ch.audio) for ch in out] == [45 * SR, 45 * SR]


def test_forced_cut_on_continuous_silence():
    out = Chunker().feed(silence(100))
    assert len(out) >= 2


def test_offsets_are_contiguous_and_flush_returns_rest():
    c = Chunker()
    chunks = c.feed(tone(100))
    rest = c.flush()
    assert chunks[1].start_sample == 45 * SR and rest.start_sample == 90 * SR
    assert len(rest.audio) == 10 * SR and c.flush() is None


def test_feed_in_small_pieces_equals_one_piece():
    data = np.concatenate([tone(25), silence(1), tone(30)])
    a, b = Chunker(), Chunker()
    whole = a.feed(data)
    pieces = [ch for i in range(0, len(data), 1600) for ch in b.feed(data[i : i + 1600])]
    assert [x.start_sample for x in whole] == [x.start_sample for x in pieces]
    assert [len(x.audio) for x in whole] == [len(x.audio) for x in pieces]


def test_quiet_room_noise_still_finds_pause():
    rng = np.random.default_rng(0)
    noise = lambda s: (rng.standard_normal(int(s * SR)) * 0.003).astype(np.float32)  # noqa: E731
    out = Chunker().feed(np.concatenate([tone(22) + noise(22), noise(1), tone(10) + noise(10)]))
    assert len(out) == 1 and 22.0 <= len(out[0].audio) / SR <= 23.0


def test_chunks_cover_all_audio():
    data = np.concatenate([tone(25), silence(1), tone(50), silence(0.7), tone(3)])
    c = Chunker()
    chunks = c.feed(data)
    rest = c.flush()
    joined = np.concatenate([ch.audio for ch in chunks] + [rest.audio])
    assert np.array_equal(joined, data)
