import json

from meeting_assistant.transcript import Segment, TranscriptWriter, format_timestamp


def test_format_timestamp():
    assert format_timestamp(0) == "00:00:00"
    assert format_timestamp(3725.9) == "01:02:05"


def test_append_writes_md_and_json(tmp_path):
    w = TranscriptWriter(tmp_path)
    w.append([Segment(1.0, 3.0, " Hej allihop ")])
    w.append([Segment(65.0, 70.0, "Nästa punkt")])
    assert (tmp_path / "transcript.md").read_text("utf-8") == "[00:00:01] Hej allihop\n[00:01:05] Nästa punkt\n"
    data = json.loads((tmp_path / "transcript.json").read_text("utf-8"))
    assert data["segments"][1] == {"start": 65.0, "end": 70.0, "text": "Nästa punkt"}


def test_empty_text_segments_skipped(tmp_path):
    w = TranscriptWriter(tmp_path)
    w.append([Segment(0, 1, "   ")])
    assert w.segments == []


def test_empty_append_creates_files(tmp_path):
    TranscriptWriter(tmp_path).append([])
    assert (tmp_path / "transcript.md").read_text("utf-8") == ""
    assert json.loads((tmp_path / "transcript.json").read_text("utf-8")) == {"segments": []}


def test_reopen_continues(tmp_path):
    TranscriptWriter(tmp_path).append([Segment(1, 2, "a")])
    w = TranscriptWriter(tmp_path)
    w.append([Segment(3, 4, "b")])
    assert [s.text for s in w.segments] == ["a", "b"]


def test_out_of_order_append_keeps_files_sorted(tmp_path):
    w = TranscriptWriter(tmp_path)
    w.append([Segment(60, 61, "later")])
    w.append([Segment(5, 6, "earlier")])
    assert [s.text for s in w.segments] == ["earlier", "later"]
    assert (tmp_path / "transcript.md").read_text("utf-8").splitlines()[0] == "[00:00:05] earlier"
