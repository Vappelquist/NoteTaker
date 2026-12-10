from datetime import datetime

import pytest

from meeting_assistant.store import (
    create_meeting,
    find_unfinished,
    get_meeting,
    list_meetings,
    read_notes,
    read_transcript,
    save_notes,
    update_meeting,
)

T = datetime(2026, 12, 10, 14, 0)


def test_create_meeting_layout(tmp_path):
    m = create_meeting(tmp_path, "Budget review", T, "sv", "kb-whisper-small")
    assert m.id == "2026-12-10 1400 Budget review"
    assert (m.path / "meeting.json").exists() and m.status == "recording"


def test_no_title_uses_default(tmp_path):
    assert create_meeting(tmp_path, None, T, "sv", "x").id == "2026-12-10 1400 Meeting"
    assert create_meeting(tmp_path, "   ", T.replace(hour=9), "sv", "x").id == "2026-12-10 0900 Meeting"


def test_title_sanitized(tmp_path):
    m = create_meeting(tmp_path, 'Q4: plan/"draft"?', T, "sv", "x")
    assert not set(m.id) & set(':/\\?*"<>|')
    assert m.title == 'Q4: plan/"draft"?'


def test_same_minute_unique(tmp_path):
    a = create_meeting(tmp_path, "Sync", T, "sv", "x")
    b = create_meeting(tmp_path, "Sync", T, "sv", "x")
    assert a.id != b.id and b.id == "2026-12-10 1400 Sync (2)"


def test_update_and_list_newest_first(tmp_path):
    a = create_meeting(tmp_path, "A", T, "sv", "x")
    create_meeting(tmp_path, "B", T.replace(hour=15), "sv", "x")
    update_meeting(a, status="ready", duration_s=60.0)
    ms = list_meetings(tmp_path)
    assert [m.title for m in ms] == ["B", "A"] and ms[1].status == "ready" and ms[1].duration_s == 60.0


def test_list_skips_broken_folders(tmp_path):
    (tmp_path / "junk").mkdir()
    (tmp_path / "bad").mkdir()
    (tmp_path / "bad" / "meeting.json").write_text("{oops", encoding="utf-8")
    assert list_meetings(tmp_path) == []


def test_list_missing_root(tmp_path):
    assert list_meetings(tmp_path / "does-not-exist") == []


def test_find_unfinished(tmp_path):
    a = create_meeting(tmp_path, "A", T, "sv", "x")
    b = create_meeting(tmp_path, "B", T, "sv", "x")
    update_meeting(b, status="ready")
    assert [m.id for m in find_unfinished(tmp_path)] == [a.id]


def test_notes_roundtrip(tmp_path):
    m = create_meeting(tmp_path, "A", T, "sv", "x")
    assert read_notes(m) is None
    save_notes(m, "# Notes")
    assert read_notes(m) == "# Notes" and get_meeting(tmp_path, m.id).has_notes


def test_read_transcript_empty_when_missing(tmp_path):
    m = create_meeting(tmp_path, "A", T, "sv", "x")
    assert read_transcript(m) == ""


def test_get_missing_meeting(tmp_path):
    with pytest.raises(KeyError):
        get_meeting(tmp_path, "nope")


def test_get_rejects_path_escape(tmp_path):
    with pytest.raises(KeyError):
        get_meeting(tmp_path / "sub", "..")
