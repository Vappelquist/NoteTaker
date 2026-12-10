"""User settings, stored as JSON in %APPDATA%\\MeetingAssistant\\settings.json."""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path


def default_meetings_dir() -> Path:
    onedrive = os.environ.get("OneDrive")
    if onedrive:
        return Path(onedrive) / "Meetings"
    return Path.home() / "Documents" / "Meetings"


def default_settings_path() -> Path:
    base = os.environ.get("APPDATA")
    return (Path(base) if base else Path.home() / ".config") / "MeetingAssistant" / "settings.json"


@dataclass
class Settings:
    meetings_dir: Path = field(default_factory=default_meetings_dir)
    language: str = "sv"
    model_size: str = "small"
    device_name: str | None = None
    window_geometry: str | None = None  # Tk "WxH+X+Y", remembered between runs


def load_settings(path: Path | None = None) -> Settings:
    path = path or default_settings_path()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return Settings()
    defaults = Settings()
    return Settings(
        meetings_dir=Path(data["meetings_dir"]) if data.get("meetings_dir") else defaults.meetings_dir,
        language=data.get("language") or defaults.language,
        model_size=data.get("model_size") or defaults.model_size,
        device_name=data.get("device_name"),
        window_geometry=data.get("window_geometry"),
    )


def save_settings(s: Settings, path: Path | None = None) -> None:
    path = path or default_settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    data = asdict(s)
    data["meetings_dir"] = str(s.meetings_dir)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
