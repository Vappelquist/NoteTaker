"""Transcript files: transcript.md ("[HH:MM:SS] text" lines) and transcript.json (segments)."""

from __future__ import annotations

import json
import os
import threading
from dataclasses import asdict, dataclass
from pathlib import Path


@dataclass(frozen=True)
class Segment:
    start: float  # seconds from meeting start
    end: float
    text: str


def format_timestamp(seconds: float) -> str:
    s = int(seconds)
    return f"{s // 3600:02d}:{s % 3600 // 60:02d}:{s % 60:02d}"


def _replace_text(path: Path, text: str) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


class TranscriptWriter:
    """Keeps the transcript files for one meeting folder up to date.

    Both files are rewritten atomically on every append (a meeting is at most a
    few thousand segments), so readers such as the MCP server or OneDrive never
    see a half-written file and segments always come out sorted.
    """

    def __init__(self, meeting_dir: Path):
        self._dir = meeting_dir
        self._lock = threading.Lock()
        self._segments: list[Segment] = []
        p = meeting_dir / "transcript.json"
        if p.exists():
            data = json.loads(p.read_text(encoding="utf-8"))
            self._segments = [Segment(float(s["start"]), float(s["end"]), s["text"]) for s in data["segments"]]

    @property
    def segments(self) -> list[Segment]:
        with self._lock:
            return list(self._segments)

    def append(self, segments: list[Segment]) -> None:
        with self._lock:
            for s in segments:
                text = s.text.strip()
                if text:
                    self._segments.append(Segment(float(s.start), float(s.end), text))
            self._segments.sort(key=lambda s: s.start)
            md = "".join(f"[{format_timestamp(s.start)}] {s.text}\n" for s in self._segments)
            _replace_text(self._dir / "transcript.md", md)
            _replace_text(
                self._dir / "transcript.json",
                json.dumps({"segments": [asdict(s) for s in self._segments]}, indent=1, ensure_ascii=False),
            )
