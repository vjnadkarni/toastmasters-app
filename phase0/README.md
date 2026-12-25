# Phase 0 — Speech Coach on the Mac

A proof of concept of the evaluation pipeline in the product requirements (v0.002). It runs only on this Mac: a small Python server with a page in your browser. Nothing is hosted online; recordings are sent only to Deepgram and Gemini for analysis, and the resulting text to Claude.

## Start it

Double-click **Start Speech Coach.command** in the repository folder. The first run sets up Python packages (about a minute), then the app opens in your browser at http://127.0.0.1:8765. Close the Terminal window to stop it.

The first time, macOS may say the file is from an unidentified developer: right-click it, choose **Open**, then **Open** again.

Requirements: Python 3.13 and ffmpeg (`brew install python@3.13 ffmpeg`), and these keys in the repository's `.env` file: `GEMINI_API_KEY`, `DEEPGRAM_API_KEY`, `ANTHROPIC_API_KEY`.

## What it does

1. **Upload** a recording (MP4, MOV, M4A, MP3, WAV; up to 16 minutes), with optional title, Pathways project, goals and notes. The timing-light toggle treats the speech as 5–7 minutes.
2. **Prepare:** ffmpeg makes a 720p copy for analysis and playback, and a mono audio file for transcription.
3. **Transcribe** (Deepgram and Gemini, audio): Deepgram gives precise word times, "um"/"uh" and repeated words; Gemini marks likely fillers ("so", "like"), false starts and cut-off words. `coach/transcript_merge.py` combines them. If the two services heard different speeches, or no speech, the analysis stops with an error instead of writing an evaluation: on near-silent audio Gemini can invent an entire speech.
4. **Observe** (Gemini, video): eye contact, gestures, posture, facial expression, audience laughter and applause.
5. **Measure** (Python, no model): t = 0 at the first spoken word, total time and timing-light status, words per minute, filler and repeated-word counts, pauses, pitch and volume variation, monotone stretches.
6. **Evaluate** (Claude): the written evaluation in commend–recommend–commend style, with every point tied to an m:ss moment.
7. **Follow-up chat** about the evaluation.

Uploaded files are deleted from Google's servers after each analysis. Deepgram requests opt out of its Model Improvement Program, so it doesn't keep the audio.

## Storage

Recordings are kept in `phase0/data/` (excluded from Git). The limit is 10 GB: when a new recording doesn't fit, the oldest video not marked **Keep** is deleted. Only the video goes; its report, transcript and metrics stay. A kept recording can't be deleted until Keep is turned off. **Delete video** frees space and keeps the report; **Delete speech** removes everything.

## Tuning

- **Prompts** are files in `prompts/` (`transcribe_v2.md`, `perceive_v1.md`, `report_v1.md`, `followup_v1.md`). To try a new version, copy one to `report_v2.md`, edit it, and set `COACH_REPORT_PROMPT=report_v2` in `.env`. Then use **Rewrite report** on any speech: it reuses the saved analysis, even if the video was deleted.
- **Settings** (in `.env`, all optional):

  | Setting | Default |
  | --- | --- |
  | `COACH_GEMINI_MODEL` | `gemini-3.8-flash` |
  | `COACH_DEEPGRAM_MODEL` | `nova-3` |
  | `COACH_CLAUDE_MODEL` | `claude-opus-5-6` |
  | `COACH_CLAUDE_EFFORT` | `medium` (low, medium, high, xhigh, max) |
  | `COACH_STORAGE_LIMIT_GB` | `10` |
  | `COACH_MAX_RECORDING_SECONDS` | `960` (16 minutes) |
  | `COACH_PAUSE_MIN_SECONDS` / `COACH_LONG_PAUSE_SECONDS` | `0.5` / `2.0` |
  | `COACH_PORT` | `8765` |

- **Token use** for each stage is shown at the bottom of every report.

## Code

| Path | Purpose |
| --- | --- |
| `coach/app.py` | Local web server and API |
| `coach/pipeline.py` | The analysis steps, in order |
| `coach/gemini_client.py`, `coach/deepgram_client.py`, `coach/claude_client.py` | Model calls |
| `coach/transcript_merge.py` | Combines the two transcripts and refuses mismatches |
| `coach/schemas.py` | JSON formats the models answer in |
| `coach/metrics.py`, `coach/audio_analysis.py` | Measurements computed in code |
| `coach/storage.py` | The 10 GB buffer, Keep and deletion |
| `coach/db.py` | SQLite database (requirements §8) |
| `static/` | The browser page |
| `tests/` | Run with `.venv/bin/python -m pytest` |

## Known limits

- Whether "so", "like" or "kind of" is a crutch is a judgement call by Gemini; expect some disagreement with a human Ah-Counter.
- Transcription assumes English.
- Analyses don't survive closing the app; an interrupted one is marked failed and can be re-run with **Re-analyse**.
