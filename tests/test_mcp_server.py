import asyncio
from datetime import datetime

import pytest

from meeting_assistant import mcp_server
from meeting_assistant.mcp_server import get_meeting, list_meetings, meeting_notes, save_notes, search_transcripts
from meeting_assistant.store import create_meeting, update_meeting
from meeting_assistant.transcript import Segment, TranscriptWriter

T = datetime(2026, 12, 10, 14, 0)


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.setattr(mcp_server, "_root", lambda: tmp_path)
    b = create_meeting(tmp_path, "Budget", T, "sv", "kb-whisper-small")
    TranscriptWriter(b.path).append([Segment(1.0, 3.0, "Vi börjar med budgeten"), Segment(65, 70, "Anna tar det")])
    update_meeting(b, status="ready", duration_s=3725.0)
    s = create_meeting(tmp_path, "Sync", T.replace(hour=15), "sv", "kb-whisper-small")
    TranscriptWriter(s.path).append([Segment(2.0, 3.0, "Kort möte")])
    update_meeting(s, status="ready", duration_s=60.0)
    r = create_meeting(tmp_path, "Live", T.replace(hour=9), "sv", "kb-whisper-small")
    TranscriptWriter(r.path).append([Segment(0.5, 1.0, "Hittills")])
    return {"root": tmp_path, "budget": b.id, "sync": s.id, "recording": r.id}


def test_list_and_filter(root):
    assert [m["title"] for m in list_meetings()] == ["Sync", "Budget", "Live"]
    assert [m["title"] for m in list_meetings(query="bud")] == ["Budget"]
    assert len(list_meetings(limit=1)) == 1


def test_list_fields(root):
    m = next(m for m in list_meetings() if m["title"] == "Budget")
    assert m == {
        "id": root["budget"],
        "title": "Budget",
        "date": "2026-12-10 14:00",
        "duration": "01:02:05",
        "status": "ready",
        "has_notes": False,
    }


def test_get_meeting_contains_transcript(root):
    out = get_meeting(root["budget"])
    assert "# Budget" in out and "## Transcript" in out and "[00:00:01] Vi börjar med budgeten" in out


def test_get_meeting_in_progress(root):
    out = get_meeting(root["recording"])
    assert out.startswith("> Note: this meeting is still recording")
    assert "Hittills" in out


def test_search_returns_timestamps(root):
    hits = search_transcripts("BUDGETEN")
    assert hits == [
        {"meeting_id": root["budget"], "title": "Budget", "timestamp": "00:00:01", "text": "Vi börjar med budgeten"}
    ]


def test_search_no_hits(root):
    assert search_transcripts("zebra") == []


def test_save_notes_then_get_includes_them(root):
    path = save_notes(root["budget"], "# Anteckningar")
    assert path.endswith("notes.md")
    assert "## Existing notes" in get_meeting(root["budget"]) and "# Anteckningar" in get_meeting(root["budget"])
    assert next(m for m in list_meetings() if m["title"] == "Budget")["has_notes"] is True


def test_unknown_id(root):
    with pytest.raises(ValueError, match="list_meetings"):
        get_meeting("nope")
    with pytest.raises(ValueError, match="list_meetings"):
        save_notes("../escape", "x")


def test_prompt_mentions_sections_and_tools(root):
    text = meeting_notes(root["budget"])
    for word in ("get_meeting", "save_notes", "Summary", "Decisions", "Action items", "Open questions", "Key quotes"):
        assert word in text


def test_server_registers_tools_and_prompt():
    tools = {t.name for t in asyncio.run(mcp_server.mcp.list_tools())}
    prompts = {p.name for p in asyncio.run(mcp_server.mcp.list_prompts())}
    assert tools == {"list_meetings", "get_meeting", "search_transcripts", "save_notes"}
    assert prompts == {"meeting_notes"}
