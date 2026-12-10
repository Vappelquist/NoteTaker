"""MCP server ("meetings") that lets Claude list, read, search and annotate recorded meetings."""

from __future__ import annotations

import json
from pathlib import Path

from mcp.server.mcpserver import MCPServer

from . import store
from .config import load_settings
from .transcript import format_timestamp

mcp = MCPServer(
    name="meetings",
    instructions=(
        "Meetings recorded with the Meeting Assistant. Use list_meetings to find a meeting, "
        "get_meeting to read its transcript, and save_notes to store notes you write. "
        "Transcripts have no speaker labels; use names only when people say them."
    ),
)


def _root() -> Path:
    return load_settings().meetings_dir


def _meeting(meeting_id: str) -> store.Meeting:
    try:
        return store.get_meeting(_root(), meeting_id)
    except KeyError:
        raise ValueError(f"No meeting with id '{meeting_id}'. Use list_meetings to see ids.") from None


@mcp.tool()
def list_meetings(limit: int = 10, query: str | None = None) -> list[dict]:
    """List recent meetings, newest first. `query` filters by title (case-insensitive)."""
    ms = store.list_meetings(_root())
    if query:
        ms = [m for m in ms if query.lower() in m.title.lower()]
    return [
        {
            "id": m.id,
            "title": m.title,
            "date": f"{m.start:%Y-%m-%d %H:%M}",
            "duration": format_timestamp(m.duration_s),
            "status": m.status,
            "has_notes": m.has_notes,
        }
        for m in ms[: max(1, limit)]
    ]


@mcp.tool()
def get_meeting(id: str) -> str:
    """Get a meeting's details and full timestamped transcript (plus saved notes, if any)."""
    m = _meeting(id)
    parts = []
    if m.status != "ready":
        parts.append(f"> Note: this meeting is still {m.status}; the transcript may be incomplete.\n")
    parts.append(f"# {m.title}\n")
    parts.append(
        f"- Date: {m.start:%Y-%m-%d %H:%M}\n- Duration: {format_timestamp(m.duration_s)}\n"
        f"- Status: {m.status}\n- Language: {m.language}\n- Meeting id: {m.id}\n"
    )
    if m.error:
        parts.append(f"- Warning: {m.error}\n")
    transcript = store.read_transcript(m).strip()
    parts.append("\n## Transcript\n\n" + (transcript or "(no speech was transcribed)") + "\n")
    notes = store.read_notes(m)
    if notes:
        parts.append("\n## Existing notes\n\n" + notes.strip() + "\n")
    return "".join(parts)


@mcp.tool()
def search_transcripts(query: str, limit: int = 20) -> list[dict]:
    """Find transcript lines containing `query` (case-insensitive) across all meetings."""
    q = query.lower()
    hits = []
    for m in store.list_meetings(_root()):
        p = m.path / "transcript.json"
        try:
            segments = json.loads(p.read_text(encoding="utf-8"))["segments"]
        except (OSError, ValueError, KeyError):
            continue
        for s in segments:
            if q in s["text"].lower():
                hits.append(
                    {"meeting_id": m.id, "title": m.title, "timestamp": format_timestamp(s["start"]), "text": s["text"]}
                )
                if len(hits) >= limit:
                    return hits
    return hits


@mcp.tool()
def save_notes(id: str, markdown: str) -> str:
    """Save (or replace) the notes for a meeting as markdown. Returns the file path."""
    return str(store.save_notes(_meeting(id), markdown))


@mcp.prompt()
def meeting_notes(id: str) -> str:
    """Write structured notes for a meeting."""
    return (
        f"Call get_meeting with id '{id}' and read the whole transcript. Then write meeting notes in the "
        "language the meeting was held in, with these sections:\n\n"
        "1. **Summary** - a short paragraph.\n"
        "2. **Decisions** - what was decided.\n"
        "3. **Action items** - who does what, with a due date when one was said.\n"
        "4. **Open questions** - unresolved issues.\n"
        "5. **Key quotes** - a few important statements with their [HH:MM:SS] timestamps.\n\n"
        "The transcript has no speaker labels: only attribute things to people who are named. "
        "Show me the notes, then offer to save them with save_notes."
    )


def main() -> None:
    mcp.run("stdio")


if __name__ == "__main__":
    main()
