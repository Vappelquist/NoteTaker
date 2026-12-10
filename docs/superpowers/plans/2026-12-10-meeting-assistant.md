# Meeting Assistant Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A laptop app that records an in-person meeting from one room mic, transcribes it locally (Swedish-first) while recording, and an MCP server that lets Claude list, read, search and save notes for those meetings.

**Architecture:** One Python package, two entry points sharing a meetings folder. `meeting-recorder` (tkinter window) captures audio to a continuously-written WAV, cuts it into ~30 s chunks at pauses, and a background worker transcribes chunks with faster-whisper + KB-Whisper, appending to `transcript.md/.json`. `meeting-mcp` (stdio MCP server) reads/writes the same folder.

**Tech Stack:** Python 3.12, uv, numpy, sounddevice, soundfile, faster-whisper, mcp (official SDK, FastMCP), tkinter, pytest.

**Spec:** `docs/superpowers/specs/2026-12-10-meeting-assistant-design.md`

## Global Constraints

- Windows 11 is the target OS for both machines; paths via `pathlib`, no POSIX-only calls.
- Python 3.12, dependencies managed by `uv` (`pyproject.toml`, `uv.lock`).
- Audio: mono, 16 kHz, 16-bit PCM WAV, written continuously to `audio.wav`; never upload audio anywhere.
- Default language `sv`; `auto` allowed. Default model KB-Whisper `small`; `medium`/`large` selectable.
- faster-whisper on CPU with `compute_type="int8"`; CUDA with `float16` if available.
- Meetings folder default: `%OneDrive%\Meetings` if the `OneDrive` env var exists, else `~\Documents\Meetings`; configurable.
- Meeting folder name: `YYYY-MM-DD HHMM <title>`; that folder name is the meeting `id`.
- Files per meeting: `meeting.json`, `audio.wav`, `transcript.md`, `transcript.json`, `notes.md` (only after save_notes).
- `status` values exactly: `recording`, `transcribing`, `ready`, `failed`.
- Transcript line format: `[HH:MM:SS] text`.
- No speaker labels, no automatic notes, no live transcript view, no installer (non-goals).
- Settings file: `%APPDATA%\MeetingAssistant\settings.json`.

## Review Focus

1. **App killed / laptop suspended mid-meeting** → `audio.wav` is a valid WAV up to the last flush, and on next launch the meeting (status `recording`/`transcribing`) is offered for recovery and gets fully transcribed. (Task 5: `test_recover_unfinished_meeting`, Task 1: `test_find_unfinished`.)
2. **Long silence or no speech at all** → chunker still cuts at max length, worker produces no hallucinated text for silent chunks (faster-whisper `vad_filter=True`), meeting ends `ready` with an empty-but-valid transcript. (Task 3: `test_forced_cut_on_continuous_silence`, Task 5: `test_silent_meeting_ends_ready`.)
3. **Titles with characters Windows forbids (`: / \ ? * " < > |`) or two meetings started in the same minute** → folder name is sanitized and made unique, never an exception. (Task 1: `test_title_sanitized`, `test_same_minute_unique`.)
4. **Claude opens a meeting that is still recording/transcribing (e.g. on the PC while OneDrive syncs)** → `get_meeting` returns the partial transcript plus status and a clear note, not an error. (Task 7: `test_get_meeting_in_progress`.)
5. **Mic unplugged mid-meeting** → stream error is caught, recording stops, what was captured is kept and transcribed, UI shows the error. (Task 5: `test_audio_source_error_stops_cleanly`.)

---

## File Structure

```
pyproject.toml                         # deps, entry points meeting-recorder / meeting-mcp
src/meeting_assistant/
  config.py        # Settings dataclass, load/save, default_meetings_dir()
  store.py         # meeting folders: create, metadata, list, read, notes, search, unfinished
  transcript.py    # Segment, format_timestamp, TranscriptWriter (md + json)
  chunker.py       # pause-based chunking of a float32 sample stream
  transcriber.py   # Transcriber protocol, WhisperTranscriber, TranscriptionWorker thread
  recorder.py      # AudioSource protocol, MicSource (sounddevice), WAV writing, keep-awake
  session.py       # RecordingSession: ties recorder+chunker+worker+store; recover()
  gui.py           # tkinter window
  mcp_server.py    # FastMCP tools + prompt
scripts/setup.ps1  # per-machine setup (laptop | pc)
README.md
tests/             # one test file per module
```

---

### Task 1: Project scaffold, settings and meeting store

**Files:**
- Create: `pyproject.toml`, `.gitignore`, `src/meeting_assistant/__init__.py`, `src/meeting_assistant/config.py`, `src/meeting_assistant/store.py`
- Test: `tests/test_config.py`, `tests/test_store.py`

**Interfaces:**
- Produces:
  - `config.Settings` dataclass: `meetings_dir: Path`, `language: str = "sv"`, `model_size: str = "small"`, `device_name: str | None = None`
  - `config.default_meetings_dir() -> Path`; `config.load_settings(path: Path | None = None) -> Settings`; `config.save_settings(s: Settings, path: Path | None = None) -> None`
  - `store.Meeting` dataclass: `id: str`, `path: Path`, `title: str`, `start: datetime`, `duration_s: float`, `language: str`, `model: str`, `status: str`, `error: str | None`, `has_notes: bool`
  - `store.create_meeting(root: Path, title: str | None, start: datetime, language: str, model: str) -> Meeting` (status `recording`)
  - `store.load_meeting(path: Path) -> Meeting`; `store.update_meeting(m: Meeting, **changes) -> Meeting` (writes `meeting.json`)
  - `store.list_meetings(root: Path) -> list[Meeting]` newest first, skipping folders without a valid `meeting.json`
  - `store.find_unfinished(root: Path) -> list[Meeting]` (status `recording` or `transcribing`)
  - `store.get_meeting(root: Path, meeting_id: str) -> Meeting` raises `KeyError` if missing
  - `store.read_transcript(m: Meeting) -> str` ("" if none); `store.read_notes(m: Meeting) -> str | None`; `store.save_notes(m: Meeting, markdown: str) -> Path`

- [ ] **Step 1: Init repo and project**

`git init`; `uv init --package --name meeting-assistant --python 3.12`; add deps `numpy sounddevice soundfile faster-whisper mcp` and dev dep `pytest`. Entry points in `pyproject.toml`: `meeting-recorder = "meeting_assistant.gui:main"`, `meeting-mcp = "meeting_assistant.mcp_server:main"`. `.gitignore`: `.venv/`, `__pycache__/`, `*.wav`.

- [ ] **Step 2: Write failing tests**

```python
# tests/test_config.py
def test_default_dir_uses_onedrive(monkeypatch, tmp_path):
    monkeypatch.setenv("OneDrive", str(tmp_path))
    assert default_meetings_dir() == tmp_path / "Meetings"

def test_default_dir_without_onedrive(monkeypatch):
    monkeypatch.delenv("OneDrive", raising=False)
    assert default_meetings_dir() == Path.home() / "Documents" / "Meetings"

def test_settings_roundtrip(tmp_path):
    p = tmp_path / "s.json"
    save_settings(Settings(meetings_dir=tmp_path, language="auto", model_size="medium", device_name="USB Mic"), p)
    s = load_settings(p)
    assert (s.language, s.model_size, s.device_name, s.meetings_dir) == ("auto", "medium", "USB Mic", tmp_path)

def test_missing_settings_gives_defaults(tmp_path):
    s = load_settings(tmp_path / "nope.json")
    assert s.language == "sv" and s.model_size == "small"

# tests/test_store.py
T = datetime(2026, 12, 10, 14, 0)

def test_create_meeting_layout(tmp_path):
    m = create_meeting(tmp_path, "Budget review", T, "sv", "kb-whisper-small")
    assert m.id == "2026-12-10 1400 Budget review"
    assert (m.path / "meeting.json").exists() and m.status == "recording"

def test_no_title_uses_default(tmp_path):
    assert create_meeting(tmp_path, None, T, "sv", "x").id == "2026-12-10 1400 Meeting"

def test_title_sanitized(tmp_path):
    m = create_meeting(tmp_path, 'Q4: plan/"draft"?', T, "sv", "x")
    assert not set(m.id) & set(':/\\?*"<>|')

def test_same_minute_unique(tmp_path):
    a = create_meeting(tmp_path, "Sync", T, "sv", "x")
    b = create_meeting(tmp_path, "Sync", T, "sv", "x")
    assert a.id != b.id and b.id == "2026-12-10 1400 Sync (2)"

def test_update_and_list_newest_first(tmp_path):
    a = create_meeting(tmp_path, "A", T, "sv", "x")
    b = create_meeting(tmp_path, "B", T.replace(hour=15), "sv", "x")
    update_meeting(a, status="ready", duration_s=60.0)
    ms = list_meetings(tmp_path)
    assert [m.title for m in ms] == ["B", "A"] and ms[1].status == "ready"

def test_list_skips_broken_folders(tmp_path):
    (tmp_path / "junk").mkdir()
    assert list_meetings(tmp_path) == []

def test_find_unfinished(tmp_path):
    a = create_meeting(tmp_path, "A", T, "sv", "x")
    b = create_meeting(tmp_path, "B", T, "sv", "x"); update_meeting(b, status="ready")
    assert [m.id for m in find_unfinished(tmp_path)] == [a.id]

def test_notes_roundtrip(tmp_path):
    m = create_meeting(tmp_path, "A", T, "sv", "x")
    assert read_notes(m) is None
    save_notes(m, "# Notes")
    assert read_notes(m) == "# Notes" and get_meeting(tmp_path, m.id).has_notes

def test_get_missing_meeting(tmp_path):
    with pytest.raises(KeyError): get_meeting(tmp_path, "nope")
```

- [ ] **Step 3: Run tests — expect FAIL (import errors)**

Run: `uv run pytest tests/test_config.py tests/test_store.py -v`

- [ ] **Step 4: Implement `config.py` and `store.py` per the Interfaces block**

`meeting.json` stores all `Meeting` fields except `path`/`has_notes` (start as ISO string). Write it atomically (write `.tmp` then `os.replace`) since OneDrive may read it mid-write. Sanitize by replacing forbidden chars with `-` and trimming trailing dots/spaces.

- [ ] **Step 5: Run tests — expect PASS**, then commit `feat: settings and meeting store`.

---

### Task 2: Transcript writer

**Files:**
- Create: `src/meeting_assistant/transcript.py`
- Test: `tests/test_transcript.py`

**Interfaces:**
- Consumes: `store.Meeting`
- Produces:
  - `Segment` dataclass: `start: float`, `end: float`, `text: str` (seconds from meeting start)
  - `format_timestamp(seconds: float) -> str` → `"HH:MM:SS"`
  - `TranscriptWriter(meeting_dir: Path)` with `append(segments: list[Segment]) -> None` (appends to `transcript.md`, rewrites `transcript.json`, keeps segments sorted by start) and `segments -> list[Segment]`. Constructing on an existing folder loads existing `transcript.json` (needed for recovery).

- [ ] **Step 1: Write failing tests**

```python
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
    w = TranscriptWriter(tmp_path); w.append([Segment(0, 1, "   ")])
    assert w.segments == []

def test_reopen_continues(tmp_path):
    TranscriptWriter(tmp_path).append([Segment(1, 2, "a")])
    w = TranscriptWriter(tmp_path); w.append([Segment(3, 4, "b")])
    assert [s.text for s in w.segments] == ["a", "b"]
```

- [ ] **Step 2: Run — expect FAIL.** `uv run pytest tests/test_transcript.py -v`
- [ ] **Step 3: Implement** (UTF-8 everywhere; text stripped).
- [ ] **Step 4: Run — expect PASS**, commit `feat: transcript writer`.

---

### Task 3: Pause-based chunker

**Files:**
- Create: `src/meeting_assistant/chunker.py`
- Test: `tests/test_chunker.py`

**Interfaces:**
- Produces:
  - `Chunk` dataclass: `start_sample: int`, `audio: np.ndarray` (float32, mono, 16 kHz)
  - `Chunker(sample_rate=16000, min_s=20.0, max_s=45.0, silence_s=0.5)` with `feed(samples: np.ndarray) -> list[Chunk]` and `flush() -> Chunk | None` (remaining audio, None if empty)

- [ ] **Step 1: Write failing tests** (helpers: `tone(sec)` = 0.3-amplitude 440 Hz sine, `silence(sec)` = zeros)

```python
def test_cuts_at_pause_after_min():
    c = Chunker()
    out = c.feed(np.concatenate([tone(25), silence(1), tone(10)]))
    assert len(out) == 1 and 25.0 <= len(out[0].audio)/16000 <= 26.0 and out[0].start_sample == 0

def test_no_cut_before_min():
    c = Chunker()
    assert c.feed(np.concatenate([tone(5), silence(1), tone(5)])) == []

def test_forced_cut_at_max_without_pause():
    out = Chunker().feed(tone(100))
    assert [len(ch.audio) for ch in out] == [45*16000, 45*16000]

def test_forced_cut_on_continuous_silence():
    out = Chunker().feed(silence(100))
    assert len(out) >= 2

def test_offsets_are_contiguous_and_flush_returns_rest():
    c = Chunker(); chunks = c.feed(tone(100)); rest = c.flush()
    assert chunks[1].start_sample == 45*16000 and rest.start_sample == 90*16000
    assert len(rest.audio) == 10*16000 and c.flush() is None

def test_feed_in_small_pieces_equals_one_piece():
    data = np.concatenate([tone(25), silence(1), tone(30)])
    a = Chunker(); b = Chunker()
    whole = a.feed(data)
    pieces = [ch for i in range(0, len(data), 1600) for ch in b.feed(data[i:i+1600])]
    assert [x.start_sample for x in whole] == [x.start_sample for x in pieces]
```

- [ ] **Step 2: Run — expect FAIL.**
- [ ] **Step 3: Implement.** Algorithm: buffer samples; analyse in 30 ms frames by RMS; a frame is silent if `rms < max(0.01, 2 * noise_floor)` where `noise_floor` is the 10th percentile RMS of the current buffer. Once buffer ≥ `min_s`, cut in the middle of the first run of silent frames lasting ≥ `silence_s`; if buffer reaches `max_s`, cut exactly at `max_s`. Continuous silence counts as a pause run, so it cuts after `min_s`.
- [ ] **Step 4: Run — expect PASS**, commit `feat: pause-based chunker`.

---

### Task 4: Transcriber and background worker

**Files:**
- Create: `src/meeting_assistant/transcriber.py`
- Test: `tests/test_transcriber.py`

**Interfaces:**
- Consumes: `Chunk` (Task 3), `Segment`, `TranscriptWriter` (Task 2)
- Produces:
  - `Transcriber` Protocol: `transcribe(audio: np.ndarray) -> list[Segment]` (times relative to the chunk)
  - `MODEL_REPOS: dict[str, str]` mapping `"small"|"medium"|"large"` → KB-Whisper repo id
  - `WhisperTranscriber(model_size: str, language: str, on_progress: Callable[[str], None] | None = None)` — loads faster-whisper lazily; `language="auto"` → pass `None`; always `vad_filter=True`; CUDA/`float16` if `ctranslate2.get_cuda_device_count() > 0` else CPU/`int8`
  - `TranscriptionWorker(transcriber: Transcriber, writer: TranscriptWriter, sample_rate: int = 16000)` (thread): `submit(chunk: Chunk)`, `finish(timeout: float | None = None) -> None` (drains queue then stops), `pending -> int`, `transcribed_until_s -> float`, `errors -> list[str]`

- [ ] **Step 1: Verify model names.** Check Hugging Face for KBLab KB-Whisper (`KBLab/kb-whisper-small`, `-medium`, `-large`) and how their CTranslate2 weights are published (subfolder or revision). Record the exact load call as a comment above `MODEL_REPOS`.

- [ ] **Step 2: Write failing tests** (`FakeTranscriber` returns `[Segment(0.5, 1.5, f"chunk{n}")]` per call and records inputs)

```python
def test_worker_offsets_segments_by_chunk_start(tmp_path):
    w = TranscriptWriter(tmp_path); worker = TranscriptionWorker(FakeTranscriber(), w)
    worker.submit(Chunk(0, np.zeros(16000, np.float32)))
    worker.submit(Chunk(16000*60, np.zeros(16000, np.float32)))
    worker.finish(timeout=5)
    assert [(s.start, s.text) for s in w.segments] == [(0.5, "chunk0"), (60.5, "chunk1")]
    assert worker.transcribed_until_s == 61.0 and worker.pending == 0

def test_worker_survives_transcriber_error(tmp_path):
    worker = TranscriptionWorker(FailingOnceTranscriber(), TranscriptWriter(tmp_path))
    worker.submit(Chunk(0, z)); worker.submit(Chunk(16000, z)); worker.finish(timeout=5)
    assert len(worker.errors) == 1 and len(worker._writer.segments) == 1

@pytest.mark.slow
def test_real_model_transcribes_sample():
    # tests/data/sv_sample.wav: ~5 s Swedish speech, generated or recorded once
    segs = WhisperTranscriber("small", "sv").transcribe(load_wav("tests/data/sv_sample.wav"))
    assert any(s.text.strip() for s in segs)
```

Register the `slow` marker in `pyproject.toml`; default `addopts = "-m 'not slow'"`.

- [ ] **Step 3: Run — expect FAIL.**
- [ ] **Step 4: Implement.** `transcribed_until_s` = end of last processed chunk (start_sample + len) / sample_rate.
- [ ] **Step 5: Run fast tests — PASS; run `uv run pytest -m slow -v` once — PASS** (downloads model). Commit `feat: whisper transcriber and worker`.

---

### Task 5: Recorder and recording session (incl. recovery)

**Files:**
- Create: `src/meeting_assistant/recorder.py`, `src/meeting_assistant/session.py`
- Test: `tests/test_session.py`

**Interfaces:**
- Consumes: Tasks 1–4.
- Produces:
  - `recorder.AudioSource` Protocol: `start(callback: Callable[[np.ndarray], None], on_error: Callable[[str], None]) -> None`, `stop() -> None` (callback gets float32 mono 16 kHz blocks)
  - `recorder.MicSource(device_name: str | None)` — sounddevice `InputStream(samplerate=16000, channels=1, dtype="float32")`; stream errors/status overflows go to `on_error`
  - `recorder.list_input_devices() -> list[str]`
  - `recorder.keep_awake(on: bool) -> None` — `ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED)` / `ES_CONTINUOUS`; no-op off Windows
  - `session.RecordingSession(settings: Settings, source: AudioSource, transcriber: Transcriber)`:
    - `start(title: str | None) -> Meeting`
    - `stop() -> Meeting` (stops source, flushes chunker, waits for worker, sets `duration_s`, status `ready`, or `failed` with `error` if every chunk failed)
    - `meeting -> Meeting | None` (current/last meeting)
    - `level -> float` (RMS of last block, 0–1), `elapsed_s -> float`, `pending_chunks -> int`, `transcribed_until_s -> float`, `error -> str | None`, `state -> "idle"|"recording"|"finishing"|"done"`
  - `session.recover(meeting: Meeting, transcriber: Transcriber) -> Meeting` — re-reads `audio.wav`, transcribes the part after the last existing segment end, marks `ready`.

Behaviour: on `start`, create meeting (status `recording`), open `audio.wav` with `soundfile.SoundFile(mode="w", samplerate=16000, channels=1, subtype="PCM_16")`, call `keep_awake(True)`. Each block → write to WAV, `flush()` the file at least every 5 s, feed chunker, submit chunks. On `stop`: status `transcribing` while draining, `keep_awake(False)`. On source error: record `error`, auto-call the stop path (keep audio, transcribe what exists).

- [ ] **Step 1: Write failing tests** (`FakeSource` pushes a given array in 0.1 s blocks on `start` from a thread, optionally raising an error mid-way; `FakeTranscriber` from Task 4)

```python
def test_full_session_creates_ready_meeting(tmp_path):
    s = RecordingSession(Settings(meetings_dir=tmp_path), FakeSource(speechlike(70)), FakeTranscriber())
    m = s.start("Budget"); wait_until(lambda: s.elapsed_s >= 70); m = s.stop()
    assert m.status == "ready" and 69 <= m.duration_s <= 71
    assert sf.info(m.path / "audio.wav").duration == pytest.approx(70, abs=0.2)
    assert len(TranscriptWriter(m.path).segments) >= 2

def test_silent_meeting_ends_ready(tmp_path):
    s = RecordingSession(Settings(meetings_dir=tmp_path), FakeSource(np.zeros(16000*30, np.float32)), EmptyTranscriber())
    s.start(None); wait_until(lambda: s.elapsed_s >= 30)
    m = s.stop()
    assert m.status == "ready" and (m.path / "transcript.md").exists()

def test_audio_source_error_stops_cleanly(tmp_path):
    s = RecordingSession(Settings(meetings_dir=tmp_path), FakeSource(speechlike(60), fail_at_s=10), FakeTranscriber())
    s.start("X"); wait_until(lambda: s.state == "done")
    m = load_meeting(s.meeting.path)
    assert s.error and m.status == "ready" and sf.info(m.path / "audio.wav").duration >= 9.5

def test_wav_readable_while_recording(tmp_path):
    s = RecordingSession(Settings(meetings_dir=tmp_path), FakeSource(speechlike(20)), FakeTranscriber())
    m = s.start("X"); wait_until(lambda: s.elapsed_s >= 12)
    assert sf.info(m.path / "audio.wav").duration >= 5   # flushed, valid header
    s.stop()

def test_recover_unfinished_meeting(tmp_path):
    m = create_meeting(tmp_path, "Crashed", datetime.now(), "sv", "x")
    sf.write(m.path / "audio.wav", speechlike(50), 16000, subtype="PCM_16")
    TranscriptWriter(m.path).append([Segment(0.5, 1.5, "early")])
    r = recover(m, FakeTranscriber())
    assert r.status == "ready" and len(TranscriptWriter(m.path).segments) > 1
```

- [ ] **Step 2: Run — expect FAIL.**
- [ ] **Step 3: Implement `recorder.py` and `session.py`.** (Test hooks: `RecordingSession` takes an optional `clock` only if needed for `elapsed_s`; otherwise derive `elapsed_s` from samples received — preferred, keeps tests deterministic.)
- [ ] **Step 4: Run — expect PASS.** Commit `feat: recording session with recovery`.

---

### Task 6: Recorder window (tkinter)

**Files:**
- Create: `src/meeting_assistant/gui.py`
- Test: manual (below); keep logic in `session.py`, GUI only polls it.

**Interfaces:**
- Consumes: `load_settings`, `save_settings`, `list_input_devices`, `MicSource`, `WhisperTranscriber`, `RecordingSession`, `find_unfinished`, `recover`.
- Produces: `main() -> None` (entry point `meeting-recorder`).

Layout per spec: Title entry, Mic dropdown (remembered in settings), big Start/Stop button, `● REC HH:MM:SS`, level meter (Canvas bar), status line ("Transcribed up to HH:MM:SS", "Finishing… N parts left", "Saved: <id>", errors in red). Settings menu: meetings folder (folder picker), language (`sv`/`auto`), model size, "Open meetings folder". Poll session every 200 ms with `after()`. Model loads in a background thread on launch with status "Loading speech model…" (first run: "Downloading…"); Start is enabled while loading — chunks just queue. On launch, if `find_unfinished` returns meetings, ask "A meeting was interrupted: <id>. Finish transcribing it?" and run `recover` in a thread. Closing the window while recording asks for confirmation and runs `stop()`. Warn (status line) if level stays ~0 for 60 s or free disk < 500 MB. Mention once under Stop: "Keep the lid open while recording."

- [ ] **Step 1: Implement `gui.py`.**
- [ ] **Step 2: Manual check:** `uv run meeting-recorder` → pick mic, record ~90 s of speech, Stop. Expected: meter moves, status advances during recording, folder contains `audio.wav`, `transcript.md` with plausible Swedish text, `meeting.json` status `ready`.
- [ ] **Step 3: Manual check recovery:** start a recording, kill the process from Task Manager after ~40 s, relaunch → prompt appears, accepting it yields status `ready` and a transcript.
- [ ] **Step 4: Commit** `feat: recorder window`.

---

### Task 7: MCP server

**Files:**
- Create: `src/meeting_assistant/mcp_server.py`
- Test: `tests/test_mcp_server.py`

**Interfaces:**
- Consumes: `load_settings`, `store.*`, `format_timestamp`, `transcript.json` format.
- Produces: `main() -> None` (runs `FastMCP("meetings").run()` over stdio) and these plain functions, each decorated as an MCP tool, taking `root: Path` via a module-level `_root()` that reads settings (tests monkeypatch `_root`):
  - `list_meetings(limit: int = 10, query: str | None = None) -> list[dict]` — keys `id, title, date, duration, status, has_notes`; `query` filters title case-insensitively
  - `get_meeting(id: str) -> str` — markdown: title, date, duration, status, then `## Transcript` (+ `## Existing notes` if present); if status not `ready`, prepend `> Note: this meeting is still <status>; the transcript may be incomplete.`
  - `search_transcripts(query: str, limit: int = 20) -> list[dict]` — case-insensitive substring over segments; keys `meeting_id, title, timestamp, text`
  - `save_notes(id: str, markdown: str) -> str` — returns the saved file path
  - Prompt `meeting_notes(id: str)` — instructs Claude to call `get_meeting(id)`, write notes with sections **Summary, Decisions, Action items (owner, due date if stated), Open questions, Key quotes (with [HH:MM:SS])**, in the meeting's language, then offer to save them with `save_notes`.
  - Unknown id → raise `ValueError("No meeting with id '<id>'. Use list_meetings to see ids.")`.

- [ ] **Step 1: Write failing tests** (call the plain functions directly)

```python
def test_list_and_filter(root):           # root fixture: two ready meetings "Budget", "Sync"
    assert [m["title"] for m in list_meetings()] == ["Sync", "Budget"]
    assert [m["title"] for m in list_meetings(query="bud")] == ["Budget"]

def test_get_meeting_contains_transcript(root):
    out = get_meeting(budget_id)
    assert "## Transcript" in out and "[00:00:01] Vi börjar med budgeten" in out

def test_get_meeting_in_progress(root):
    out = get_meeting(recording_id)
    assert out.startswith("> Note: this meeting is still recording")

def test_search_returns_timestamps(root):
    hits = search_transcripts("BUDGETEN")
    assert hits[0]["timestamp"] == "00:00:01" and hits[0]["meeting_id"] == budget_id

def test_save_notes_then_get_includes_them(root):
    save_notes(budget_id, "# Anteckningar")
    assert "## Existing notes" in get_meeting(budget_id)

def test_unknown_id(root):
    with pytest.raises(ValueError, match="list_meetings"): get_meeting("nope")
```

- [ ] **Step 2: Run — expect FAIL.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run — expect PASS.** Then smoke test: `npx @modelcontextprotocol/inspector uv --directory <repo> run meeting-mcp` (or a short stdio client script) lists the 4 tools and the prompt. Commit `feat: MCP server for meetings`.

---

### Task 8: Setup script, README, end-to-end check

**Files:**
- Create: `scripts/setup.ps1`, `README.md`

**Interfaces:**
- Consumes: entry points `meeting-recorder`, `meeting-mcp`.

`setup.ps1 -Role laptop|pc`:
- Installs uv if missing (`winget install astral-sh.uv`, fall back to the official install script), runs `uv sync`.
- `laptop`: creates a Desktop shortcut "Meeting Recorder" targeting `<repo>\.venv\Scripts\pythonw.exe -m meeting_assistant.gui` (no console window), working directory `<repo>`.
- Both: registers the MCP server in Claude Desktop config. Locate config at `%APPDATA%\Claude\claude_desktop_config.json`, or the MSIX location `%LOCALAPPDATA%\Packages\Claude_*\LocalCache\Roaming\Claude\claude_desktop_config.json` if that exists; create if absent; merge (never overwrite) a `mcpServers.meetings` entry `{"command": "<full path to uv.exe>", "args": ["--directory", "<repo>", "run", "meeting-mcp"]}`; back up the file first. Print the equivalent `claude mcp add meetings -- uv --directory <repo> run meeting-mcp` for Claude Code.
- Prints "Restart Claude Desktop to load the meetings connector."

README: what it is, setup per machine, daily use (Start → Stop → in Claude: "list my meetings" / "write notes for the Budget meeting"), privacy note from spec, troubleshooting (mic not listed, model download, OneDrive not syncing yet).

- [ ] **Step 1: Write `setup.ps1` and README.**
- [ ] **Step 2: Run `scripts/setup.ps1 -Role pc` on this PC.** Expected: `uv sync` succeeds, config contains `meetings` entry, backup file exists.
- [ ] **Step 3: End-to-end:** record a short meeting with `meeting-recorder`, restart Claude Desktop, ask "list my meetings" then "write notes for it and save them". Expected: Claude calls `list_meetings`, `get_meeting`, `save_notes`; `notes.md` appears in the meeting folder.
- [ ] **Step 4: Full test run** `uv run pytest -v` → all pass. Commit `feat: setup script and README`.
