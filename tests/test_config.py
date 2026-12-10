from pathlib import Path

from meeting_assistant.config import Settings, default_meetings_dir, load_settings, save_settings


def test_default_dir_uses_onedrive(monkeypatch, tmp_path):
    monkeypatch.setenv("OneDrive", str(tmp_path))
    assert default_meetings_dir() == tmp_path / "Meetings"


def test_default_dir_without_onedrive(monkeypatch):
    monkeypatch.delenv("OneDrive", raising=False)
    assert default_meetings_dir() == Path.home() / "Documents" / "Meetings"


def test_settings_roundtrip(tmp_path):
    p = tmp_path / "s.json"
    save_settings(
        Settings(meetings_dir=tmp_path, language="auto", model_size="medium", device_name="USB Mic"), p
    )
    s = load_settings(p)
    assert (s.language, s.model_size, s.device_name, s.meetings_dir) == ("auto", "medium", "USB Mic", tmp_path)


def test_missing_settings_gives_defaults(tmp_path):
    s = load_settings(tmp_path / "nope.json")
    assert s.language == "sv" and s.model_size == "small"


def test_corrupt_settings_gives_defaults(tmp_path):
    p = tmp_path / "s.json"
    p.write_text("{not json", encoding="utf-8")
    assert load_settings(p).language == "sv"


def test_settings_geometry_roundtrip(tmp_path):
    p = tmp_path / "s.json"
    save_settings(Settings(meetings_dir=tmp_path, window_geometry="500x700+10+20"), p)
    assert load_settings(p).window_geometry == "500x700+10+20"


def test_settings_without_geometry_loads(tmp_path):
    p = tmp_path / "s.json"
    p.write_text('{"meetings_dir": "C:/x", "language": "sv"}', encoding="utf-8")
    assert load_settings(p).window_geometry is None
