# Meeting Assistant — Design

Date: 2026-12-10 · Status: draft, awaiting approval

## Intent

A personal meeting assistant for **in-person meetings**. One microphone sits in the
middle of the room, plugged into a **laptop**. The assistant records the meeting and
turns speech into a transcript. That transcript is then available **inside a Claude
chat**, where Claude writes the notes and the user keeps working with it afterwards
(follow-up emails, action lists, questions about what was said).

Why: get good notes from meetings without anyone taking them by hand, and be able to
keep working with the meeting content in Claude instead of copying files around.

## Goals

- Start/stop recording with one click on the laptop; nothing to babysit during the meeting.
- A timestamped transcript is ready within a minute or two after pressing Stop.
- In Claude (Desktop or Code), the user can say "open today's meeting" and Claude can
  list meetings, read a transcript, write notes, and save those notes next to it.
- Works well for **Swedish**, handles English too.
- Everything except the Claude chat itself runs locally: audio never leaves the machine.

## Non-goals (v1)

- Speaker identification ("who said what"). Unreliable with one room mic. Claude can
  still use names that are said aloud.
- Notes generated automatically without opening Claude (that was approach B; it can be
  added later on top of this design without changes).
- Live display of the transcript during the meeting.
- Video calls / capturing system audio.
- An installer or `.exe`. v1 runs from a desktop shortcut.
- Re-transcribing on the stationary PC's GPU (possible future add-on, see below).

## Anti-goals (a failure even if it "works")

- **Losing a recording.** A crash, closed lid or full disk mid-meeting must never
  destroy what was already recorded.
- Needing technical steps at meeting time (terminals, commands, config edits).
- Audio being uploaded anywhere.

## Constraints

- Claude cannot process audio; a local speech-to-text model is required.
- Recording machine is a laptop of unknown spec, likely **without an NVIDIA GPU** →
  transcription must be practical on CPU.
- The user's main PC (RTX 4060, i5-13400F, 16 GB, Windows 11, Swedish locale) has
  no Python installed yet. The laptop presumably runs Windows too.
- The user may want to open meetings in Claude on either the laptop or the PC.

## Approaches considered

| | Approach | Trade-off |
|---|---|---|
| **A (chosen)** | Local recorder + local transcription + MCP server that exposes meetings to Claude; Claude writes notes in the chat | No API key or extra cost; notes appear when asked for, not automatically |
| B | A + Claude API call writes notes automatically at Stop | Notes ready immediately; needs a separately billed API key, more setup |
| C | Record + transcribe to a file, upload to claude.ai by hand | Simplest; no real connection, manual file handling every time |

The user picked **A**. B remains a clean future add-on.

## Design

Two programs sharing one **meetings folder**:

```
 Laptop                                        Laptop or PC
┌────────────────────────────┐               ┌─────────────────────────┐
│ Recorder app (window)      │  writes to    │ MCP server (stdio)      │
│  mic → audio.wav           │ ───────────►  │  list / read / search   │
│  chunks → transcriber      │  Meetings/    │  save_notes             │
│  → transcript.md/.json     │  (OneDrive)   │        ▲                │
└────────────────────────────┘               │  Claude Desktop / Code  │
                                             └─────────────────────────┘
```

### 1. Recorder app

Small always-on-top-optional window (tkinter, ships with Python, no extra UI deps):

```
┌ Meeting Assistant ───────────────────┐
│ Title: [Budget review              ] │
│ Mic:   [USB Conference Mic       ▼]  │
│                                      │
│   ● REC   00:42:17   ▮▮▮▮▮▯▯▯ level  │
│                                      │
│        [ Stop ]                      │
│ Transcribed up to 00:41:30           │
└──────────────────────────────────────┘
```

- Title is optional; defaults to the date/time.
- Mic choice is remembered between runs.
- A live level meter so the user can see the mic is actually picking up sound.
- Audio is captured mono, 16 kHz, and **written to disk continuously** (WAV via
  `soundfile`, flushed regularly) so a crash leaves a usable file. On next launch the
  app notices an unfinished meeting and offers to finish transcribing it.
- Warn if the mic goes silent for a long time or disk space runs low.
- While recording, keep Windows from sleeping (`SetThreadExecutionState`); the user
  should still be told that closing the lid may suspend the laptop.
- A 1-hour meeting is ~115 MB of WAV; fine for disk and OneDrive.

### 2. Transcription (during the meeting)

- Engine: **faster-whisper** (CTranslate2), CPU int8 by default, CUDA if available.
- Model: **KB-Whisper** (KBLab, Swedish-tuned Whisper). Default size chosen for
  CPU so transcription keeps pace with speech (start with `small`, allow `medium` /
  `large` in settings). Builder must verify the exact model repo names and
  CTranslate2 availability on Hugging Face.
- Language: setting, default `sv`; `auto` available for mixed/English meetings.
- **Chunked while recording:** audio is cut into ~30 s chunks at a pause (VAD) and
  queued to a background worker. Timestamps are offset to meeting time and appended
  to the transcript as they finish. At Stop, only the remaining queue is processed,
  with progress shown, so the transcript is ready within a minute or two even on CPU.
- If the laptop is too slow to keep up, the queue just grows and finishes after
  Stop; nothing is lost.
- First run downloads the model (show progress; after that works offline).

### 3. Meetings folder

Default location: `OneDrive\Meetings` if OneDrive exists, else `Documents\Meetings`
(configurable). Using OneDrive means the PC sees the laptop's meetings automatically.

```
Meetings/
  2026-12-10 1400 Budget review/
    meeting.json      # id, title, start, duration, language, model, status
    audio.wav
    transcript.md     # "[00:12:04] text…" — readable for humans and Claude
    transcript.json   # segments with start/end times
    notes.md          # written by Claude via save_notes (absent until then)
```

`status`: `recording` → `transcribing` → `ready` (or `failed` with error text).

### 4. MCP server ("meetings" connector)

Python, official `mcp` SDK, stdio transport, reads the same folder. Tools:

| Tool | Purpose |
|---|---|
| `list_meetings(limit=10, query?)` | Recent meetings: id, title, date, duration, status, has notes |
| `get_meeting(id)` | Metadata + full transcript text (+ existing notes if any) |
| `search_transcripts(query)` | Find meetings/passages mentioning a word or name, with timestamps |
| `save_notes(id, markdown)` | Write/overwrite `notes.md` for that meeting |

Plus an MCP **prompt** `meeting_notes` giving Claude a default notes structure:
summary, decisions, action items (owner + due date when said), open questions,
key quotes with timestamps. The user can ask for any other format in chat.

`id` = folder name. A 1-hour meeting is roughly 10k words, which fits comfortably in
a chat; no chunking/summarising in the server.

Registered in Claude Desktop (`claude_desktop_config.json`) and/or Claude Code
(`claude mcp add`), on whichever machine(s) the user chats from.

### 5. Setup & running

- Python 3.12 managed with **uv**; one repo containing both programs.
- A setup script per machine: installs uv/Python deps, (laptop) creates a desktop
  shortcut for the recorder, registers the MCP server with Claude.
- The PC only needs the MCP server part; no GPU work happens there in v1.

## Privacy

Audio and transcription stay on the user's machines (plus OneDrive if used). The
transcript text is sent to Claude only when the user opens a meeting in a chat.

## Decided by the user

- In-person meetings, one room mic, recording on a laptop.
- Claude writes the notes; meetings must be usable in a Claude chat afterwards.
- Approach A.

## My calls (correct me)

- KB-Whisper + faster-whisper, Swedish default, transcribe in chunks during recording.
- tkinter window, not a tray icon or web page.
- OneDrive-backed meetings folder so laptop and PC share it.
- No speaker labels in v1.
- MCP tools and notes structure as listed above.

## Left to the builder

- Exact KB-Whisper model names/sizes and CPU speed check on a typical laptop.
- VAD/chunk-boundary details, worker threading, WAV flushing strategy.
- Test approach (transcription can be tested with short sample audio files).
- Recovery UX for interrupted meetings, within the anti-goals above.

## Possible later

- Approach B: automatic notes at Stop via the Claude API.
- "Re-transcribe on PC" using the RTX 4060 and a large model for higher quality.
- Speaker diarization.
