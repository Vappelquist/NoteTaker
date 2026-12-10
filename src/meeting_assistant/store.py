"""Meeting folders: one folder per meeting, named '<YYYY-MM-DD HHMM> <title>'.

The folder name is the meeting id. meeting.json holds metadata; transcript and
notes live next to it.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path

from .fileutil import write_text_atomic

STATUSES = ("recording", "transcribing", "ready", "failed")
DEFAULT_TITLE = "Meeting"
_FORBIDDEN = re.compile(r'[:/\\?*"<>|\x00-\x1f]')


@dataclass(frozen=True)
class Meeting:
    id: str
    path: Path
    title: str
    start: datetime
    duration_s: float
    language: str
    model: str
    status: str
    error: str | None
    has_notes: bool


def _safe_name(title: str) -> str:
    name = _FORBIDDEN.sub("-", title).strip().rstrip(". ")
    return name[:80] or DEFAULT_TITLE


def _write_json_atomic(path: Path, data: dict) -> None:
    write_text_atomic(path, json.dumps(data, indent=2, ensure_ascii=False))


def _write_meta(m: Meeting) -> None:
    _write_json_atomic(
        m.path / "meeting.json",
        {
            "id": m.id,
            "title": m.title,
            "start": m.start.isoformat(),
            "duration_s": m.duration_s,
            "language": m.language,
            "model": m.model,
            "status": m.status,
            "error": m.error,
        },
    )


def create_meeting(root: Path, title: str | None, start: datetime, language: str, model: str) -> Meeting:
    title = (title or "").strip() or DEFAULT_TITLE
    root.mkdir(parents=True, exist_ok=True)
    base = f"{start:%Y-%m-%d %H%M} {_safe_name(title)}"
    name, n = base, 1
    while True:
        try:
            (root / name).mkdir()
            break
        except FileExistsError:
            n += 1
            name = f"{base} ({n})"
    m = Meeting(name, root / name, title, start, 0.0, language, model, "recording", None, False)
    _write_meta(m)
    return m


def load_meeting(path: Path) -> Meeting:
    data = json.loads((path / "meeting.json").read_text(encoding="utf-8"))
    return Meeting(
        id=path.name,
        path=path,
        title=data["title"],
        start=datetime.fromisoformat(data["start"]),
        duration_s=float(data.get("duration_s", 0.0)),
        language=data.get("language", ""),
        model=data.get("model", ""),
        status=data.get("status", "failed"),
        error=data.get("error"),
        has_notes=(path / "notes.md").exists(),
    )


def update_meeting(m: Meeting, **changes) -> Meeting:
    if "status" in changes and changes["status"] not in STATUSES:
        raise ValueError(f"bad status {changes['status']!r}")
    new = replace(m, **changes)
    _write_meta(new)
    return new


def list_meetings(root: Path) -> list[Meeting]:
    if not root.is_dir():
        return []
    out = []
    for p in root.iterdir():
        if not p.is_dir():
            continue
        try:
            out.append(load_meeting(p))
        except (OSError, ValueError, KeyError, TypeError):
            continue
    out.sort(key=lambda m: (m.start, m.id), reverse=True)
    return out


def find_unfinished(root: Path) -> list[Meeting]:
    return [m for m in list_meetings(root) if m.status in ("recording", "transcribing")]


def get_meeting(root: Path, meeting_id: str) -> Meeting:
    path = root / meeting_id
    if Path(meeting_id).name != meeting_id or meeting_id in (".", "..") or not path.is_dir():
        raise KeyError(meeting_id)
    try:
        return load_meeting(path)
    except (OSError, ValueError, KeyError, TypeError) as e:
        raise KeyError(meeting_id) from e


def read_transcript(m: Meeting) -> str:
    p = m.path / "transcript.md"
    return p.read_text(encoding="utf-8") if p.exists() else ""


def read_notes(m: Meeting) -> str | None:
    p = m.path / "notes.md"
    return p.read_text(encoding="utf-8") if p.exists() else None


def save_notes(m: Meeting, markdown: str) -> Path:
    p = m.path / "notes.md"
    write_text_atomic(p, markdown)
    return p


def find_recoverable(root: Path) -> list[Meeting]:
    """Meetings worth offering to finish: interrupted ones, and failed ones that have audio."""
    out = []
    for m in list_meetings(root):
        wav = m.path / "audio.wav"
        has_audio = wav.exists() and wav.stat().st_size > 44
        if m.status in ("recording", "transcribing") or (m.status == "failed" and has_audio):
            out.append(m)
    return out
