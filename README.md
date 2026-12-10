# Meeting Assistant

Records in-person meetings from a room microphone, transcribes them on your own
computer, and lets Claude read them so it can write notes and keep working with you.

- **Meeting Recorder** (laptop): a small window. Press Start, press Stop.
  Speech is transcribed in the background while the meeting runs.
- **meetings connector** (any computer with Claude Desktop or Claude Code): lets
  Claude list meetings, read transcripts, search them, and save notes.

Audio never leaves your computers. A transcript is sent to Claude only when you
open that meeting in a chat.

## Setup

Put this folder somewhere permanent first (for example `C:\Users\<you>\Projects\meeting-assistant`).
If you move it later, run setup again.

On the **laptop** that records meetings:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\setup.ps1 -Role laptop
```

On the **PC** (or any computer where you only chat with Claude):

```powershell
powershell -ExecutionPolicy Bypass -File scripts\setup.ps1 -Role pc
```

Setup installs `uv` and Python if needed, plus the dependencies (into
`%USERPROFILE%\.uv`). On the laptop it creates a **Meeting Recorder** desktop shortcut.
On both, it adds the `meetings` connector to Claude Desktop after backing up the
existing config. Then **quit and restart Claude Desktop**.
For Claude Code, run the `claude mcp add ...` line that setup prints.

The first recording downloads the speech model (~0.5 GB for "small"); after that it
works offline.

## Daily use

1. Open **Meeting Recorder**, type a title (optional), pick the mic, press **Start recording**.
   Keep the laptop lid open. The level bar should move when people talk.
2. Press **Stop** when the meeting ends. The transcript is ready a minute or so later.
3. In Claude, try:
   - "List my meetings"
   - "Write notes for the budget meeting and save them" (or use the `meeting_notes` prompt)
   - "Search my meetings for what we said about hiring"
   - "Draft a follow-up email with the action items"

## Where things are saved

Meetings go to `OneDrive\Meetings` if you use OneDrive, which lets the PC see the
laptop's meetings automatically. Otherwise they go to `Documents\Meetings`. You can
change this under **Settings → Choose meetings folder…** (set the same folder on both
machines).

```
Meetings/2026-12-10 1400 Budget review/
  meeting.json  audio.wav  transcript.md  transcript.json  notes.md
```

## Settings

- **Language**:
  - **Swedish** (default) uses KB-Whisper, tuned for Swedish.
  - **English** and **Auto-detect** use standard Whisper. Pick Auto-detect for mixed meetings.
- **Model**:
  - **small** keeps up with speech on most laptops.
  - **medium** and **large** are more accurate but slower. On a laptop they may need a while after Stop.

## Troubleshooting

- **Mic not listed**: plug it in, then click the Mic dropdown to refresh.
- **"No sound for a minute"**: wrong mic selected, or it's muted in Windows.
- **App closed or crashed mid-meeting**: open it again. It offers to finish
  transcribing the interrupted meeting, and the audio is kept either way.
- **Claude doesn't see the connector**: fully quit Claude Desktop (tray icon → Quit) and reopen.
- **PC doesn't see new meetings**: wait for OneDrive to finish syncing.

## Development

```powershell
$env:UV_PROJECT_ENVIRONMENT = "$env:USERPROFILE\.uv\envs\meeting-assistant"
uv run pytest            # fast tests
uv run pytest -m slow    # also runs the real speech models (downloads them)
```

Design: `docs/superpowers/specs/2026-12-10-meeting-assistant-design.md`.
