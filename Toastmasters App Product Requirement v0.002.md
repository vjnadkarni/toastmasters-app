# Toastmasters App — Product Requirements

**Version:** 0.002
**Status:** Draft
**Owner:** Vijay Nadkarni
**Date:** 2026-12-20
**Intended reader:** Claude Code (implementation) and the product owner

---

## 1. Summary

A personal speech-practice app that evaluates a recorded Toastmasters speech and gives specific, actionable feedback on delivery, filler words, repeated words, audience interest and humor. The owner uses it first on their own speeches. Once satisfied with the quality of its feedback, the owner offers it to fellow club members for both club speeches and home practice.

The app does not replace a human Toastmasters evaluator. It gives the speaker a detailed, repeatable second opinion they can use before and after a meeting.

**Platforms:** a short Phase 0 proof of concept on the owner's Mac, then an iOS app (Phase 1 and 2). Android follows once the iOS app works well. No web (browser) app is planned; this may be revisited after the trial.

## 2. Goals

1. Turn a video or audio recording of a speech into a structured evaluation within a few minutes.
2. Make feedback specific: tie each observation to a timestamp in the speech (see §5.0).
3. Track progress over time across speeches (for example, filler words per minute falling from speech to speech), even after the original video has been deleted.
4. Speak the language of Toastmasters: Pathways projects, timing lights, Ah-Counter, Grammarian, and the commend–recommend–commend evaluation style.

### Non-goals (v0)

- Live feedback while a speech is being delivered, **except the timing lights** (§5.1), which are shown live during in-app recording.
- Replacing club roles or submitting anything to Toastmasters Base Camp.
- Recording infrastructure for a club meeting room.
- Social features, leaderboards or sharing between members.
- A web (browser) app.
- Showing API costs in dollars (token counts only; see §9).

## 3. Users

| User | Phase | Need |
| --- | --- | --- |
| Owner (single user) | Phase 0 (Mac), Phase 1 (iOS) | Evaluate own rehearsals and club speeches; refine the feedback quality |
| Club members | Phase 2 (iOS) | Practise at home and review club speeches with private, individual results |

**Context:** club speeches are rarely recorded today (usually only for contests). Home practice recordings are therefore expected to be the most common input, at least at first.

## 4. Core user flow

1. Speaker creates a new **speech session**: title, Pathways path and project (optional), whether it is a rehearsal or a delivered speech, and whether timing lights are on (§5.1).
2. Speaker either:
   - **records in the app** (video with audio, or audio only), with the timing lights shown on screen if they are on; or
   - **imports a recording** made separately, from Photos or from a folder in Files. The app copies it into its own storage; the original is left where it was.
3. When saving, the app proposes a default name from the date and time (§6.3); the speaker can rename it.
4. Optionally, speaker attaches the speech notes, cue card or draft text, and states their own goals for this speech (e.g. "more pauses", "use the full 7 minutes").
5. App processes the recording (§7) and shows progress.
6. App presents the **evaluation report** (§5).
7. Speaker can ask follow-up questions about the evaluation in a chat ("How could I make the opening stronger?").
8. The session, metrics and report are saved to the speaker's history for comparison with later speeches.

## 5. Evaluation report — required contents

### 5.0 Timestamps

- Every timestamped item (filler word, repeated word, pause, laugh, gesture note, etc.) is shown as **minutes:seconds** (e.g. `3:07`).
- **t = 0 is the first spoken word** of the speech, not the start of the recording. The app detects it automatically; the speaker can adjust it.
- Tapping a timestamp jumps to that point in the recording, while the recording still exists (§6.2).

### 5.1 Timing and timing lights

- Total speaking time (from t = 0 to the last spoken word), compared with the target range.
- **Timing lights** are a per-session toggle (on / off).
- When on, every speech is treated for now as a conventional **5–7 minute** speech:

  | Time | Signal |
  | --- | --- |
  | 5:00 | Green |
  | 6:00 | Yellow |
  | 7:00 | Red |
  | 7:30 | Red with a large **X** across the screen: overtime, disqualified |

- **Under time:** a speech that ends before **4:30** is flagged as under time (disqualified under contest rules).
- During in-app recording, the lights are shown live on screen. For imported recordings, the light points are marked on the report's timeline only.
- Time per section (opening, body, conclusion) where sections can be identified.

### 5.2 Filler words (Ah-Counter)

- Count and rate per minute of fillers: "um", "uh", "ah", "er", "like", "you know", "so", "basically", "actually", "right?" (list configurable).
- Words that are often used correctly ("so", "like", "actually", "right") are counted only when used as fillers. The report separates **certain** fillers from **likely** ones.
- Each occurrence timestamped (§5.0).

### 5.3 Repeated words and false starts

- **Repeated words** (e.g. "the the", "I I think") and **false starts** (a sentence abandoned and restarted) are flagged, counted and timestamped. This is a key area speakers are evaluated on and try to improve.
- Overused words or phrases across the whole speech (e.g. "really" said 14 times) are noted separately.

### 5.4 Vocal delivery

- Speaking pace (words per minute), with variation over the speech.
- Pauses: count, length and placement; flag key lines that were rushed with no pause after them.
- Vocal variety: pitch and volume variation; flag long monotone stretches.
- These are measured from the audio, not estimated by a model (§7).

### 5.5 Body language and eye contact (video only)

- Eye contact: share of time looking toward the audience or camera versus down at notes.
- Gestures: frequency and whether they appear purposeful or repetitive.
- Posture and movement: swaying, pacing, hands in pockets, gripping the lectern.
- Facial expression relative to content (e.g. smiling during a humorous line).

### 5.6 Content and structure

- Clarity of the opening, body and conclusion.
- Whether the speech has a clear central message, and a one-line statement of what the app understood it to be.
- Use of stories and anecdotes; specificity of details.
- Strength of the closing and any call to action.

### 5.7 Audience interest

- Moments likely to hold or lose attention, with reasons (a story begins, a long list of facts, a repeated point).
- If audience sound is present in the recording: laughter, applause and silence detected and timestamped.
- An overall engagement curve across the speech.

### 5.8 Humor

- Lines identified as intended humor, and whether a laugh or reaction followed (when audience audio is present).
- Timing of pauses after laugh lines.
- Note whether humor fits the speech's tone (e.g. serious closing kept free of jokes).

### 5.9 Language (Grammarian)

- Grammar slips and awkward phrasing, with suggested rewording.
- Notable word choices or phrases worth keeping.

### 5.10 Summary in Toastmasters evaluation style

- **Commend:** two or three specific strengths.
- **Recommend:** two or three specific, prioritized improvements.
- **Commend:** a closing encouragement.
- If the speaker stated goals in step 4, say explicitly whether each goal was met.

### 5.11 Pathways project fit (optional)

- If a Pathways project was selected, comment on how well the speech meets that project's stated objectives. The objectives text is supplied by the owner.

## 6. Recording and local storage

### 6.1 Recording

- In-app video is recorded at **1080p, 30 fps, HEVC** (configurable down to 720p). Audio-only recording is also available.
- **Hard stop at 16:00.** All recordings stop automatically at 16 minutes, whatever the timing-light setting. This allows Pathways long-form speeches (up to 15 minutes) plus a one-minute buffer, and prevents runaway file sizes.
- Imported recordings longer than 16:00 are not accepted; the app explains why.
- Approximate file sizes (iPhone HEVC):

  | Quality | Per minute | 7-min speech | 16-min speech |
  | --- | --- | --- | --- |
  | 720p, 30 fps | ~40 MB | ~280 MB | ~0.65 GB |
  | 1080p, 30 fps (default) | ~60 MB | ~420 MB | ~1 GB |
  | 4K, 30 fps (imports only) | ~170 MB | ~1.2 GB | ~2.7 GB |
  | Audio only (AAC) | ~1 MB | ~7 MB | ~16 MB |

- Before analysis, the app makes a smaller copy of large imports (e.g. 4K) to keep upload time and model limits in check.

### 6.2 Storage buffer

- Recordings are stored as files in the app's own storage on the iPhone (Phase 1) or on the Mac (Phase 0).
- The storage is a **circular buffer of 10 GB**: when a new recording would exceed 10 GB, the **oldest recording that is not marked Keep** is deleted to make room.
- Only the **recording file** (video with its audio, or audio only) is deleted. The transcript, metrics, perception results, report and follow-up chat are retained for as long as the user wants them, so the history and trend charts (§8) keep growing.
- After a recording is deleted, the report remains readable and can be **regenerated by Claude** from the saved perception results; only a full re-analysis needs the recording.
- **Keep flag:** a recording marked Keep is never deleted by the buffer, and cannot be deleted by the user while Keep is on. The user must turn Keep off first.
- If kept recordings fill the buffer so a new recording cannot fit, the app says so before recording starts and asks the user to free space.
- **Storage display:** the app shows prominently how much of the 10 GB is used, and how much each recording takes.
- **Deleting:** the user can at any time delete an individual recording, or all recordings (kept ones excepted). Deleted files are removed from the device, returning the space to the iPhone.
- **Deleting a speech entirely** (recording plus all derived data: transcript, metrics, report, chat) is a separate, clearly labelled action, to meet the privacy requirement in §9.

### 6.3 Naming

- Default name: **month name, day, year, hours, minutes** in 24-hour time, e.g. `Dec-20-2026-09-15`.
- The user can rename a recording when it is saved and at any time afterwards.
- The date and time are also stored as data, so sorting does not depend on the name.

## 7. Processing architecture

| Stage | Component | Responsibility |
| --- | --- | --- |
| Transcription | Speech-to-text that **keeps disfluencies** (model to be chosen in Phase 0) | Transcript with word-level timestamps, including "um", "uh", repeated words and false starts |
| Perception | **Gemini** (model configurable) | Analyze the video and audio: eye contact, gestures, posture, facial expression, audience sounds (laughter, applause), plus a cross-check of the transcript |
| Measurement | App code (Python in Phase 0, Swift in Phase 1) | Compute deterministic metrics: total time, t = 0, words per minute, filler and repeated-word counts, pause statistics, pitch and volume variation |
| Reasoning and writing | **Claude** (model configurable) | Combine perception output, the transcript, metrics, speaker notes and goals; write the evaluation report and the commend–recommend–commend summary; answer follow-up questions |

**Pipeline:**
1. Save the recording → create a processing job.
2. Transcribe with word-level timestamps; detect t = 0.
3. Send the recording to Gemini with a structured prompt; receive **structured JSON** (schema in §8).
4. Compute deterministic metrics in code rather than trusting model arithmetic.
5. Send the perception JSON, transcript, metrics, notes and goals to Claude; receive the report as structured JSON plus readable text.
6. Save everything; render the report.

**By phase:**
- **Phase 0 (Mac):** the pipeline is written in Python with a minimal front end that is a **local page in the Mac's browser**, served by the same Python program and started from a double-clickable icon (no command line needed). It runs only on the owner's Mac and is not a web app; nothing is hosted online. The page is discarded at Phase 1. Phase 0 is the reference version of the pipeline: prompts, JSON formats and metric definitions are tuned here.
- **Phase 1 (iOS):** the app is written in Swift and does recording, storage, measurement and display on the iPhone. The prompts, JSON formats and metric definitions carry over from Phase 0; the Python measurement code is re-implemented in Swift.
- **Cloud (proposed, to confirm):** no app server. The only cloud components are the AI services and a thin layer (e.g. a Supabase Edge Function) that holds the API keys so they are never stored in the iPhone app. In Phase 1, with a single user, the app may call the APIs directly with keys kept in the iPhone Keychain, and add the thin layer in Phase 2. Supabase also provides accounts in Phase 2.

**Requirements:**
- Model names and API keys are configuration, not hard-coded. API keys are never stored in the app bundle.
- Prompts are stored as versioned files so they can be tuned without code changes.
- Each stage's raw output is saved so a report can be regenerated with improved prompts without re-recording.
- Every model call records the model used and its input and output token counts (§9).

## 8. Data model (initial)

- **User:** id, name, email, created_at.
- **Speech session:** id, user_id, title, pathways_path, pathways_project, timing_lights_on, target_min_seconds, target_max_seconds, type (rehearsal | delivered), speaker_goals, notes_text, created_at.
- **Recording:** id, session_id, name, source (in_app | photos | files), media_type (video | audio), file_path (null once deleted), file_size_bytes, duration_seconds, speech_start_offset_seconds (t = 0), keep (bool), recorded_at, file_deleted_at (nullable).
- **Transcript:** id, recording_id, model_name, words (each with text, start and end time from t = 0, and flags: filler, filler_likely, repeated, false_start).
- **Perception result:** id, recording_id, model_name, prompt_version, raw_json, created_at. Every timestamped event in raw_json carries a minutes:seconds time from t = 0.
- **Metrics** (one row per recording, independent of other recordings): id, recording_id, total_seconds, under_time (bool), over_time (bool), words_per_minute, filler_count, filler_per_minute, filler_likely_count, repeated_word_count, false_start_count, pause_count, avg_pause_seconds, pitch_variation, volume_variation, eye_contact_ratio (nullable).
- **Evaluation report:** id, recording_id, perception_result_id, model_name, prompt_version, report_json, report_text, created_at.
- **Follow-up message:** id, report_id, role (user | assistant), content, created_at.
- **Model usage:** id, recording_id, stage (transcription | perception | report | follow_up), model_name, input_tokens, output_tokens, created_at.

Metrics are per recording for now; whole-session metrics may be added later.

## 9. Non-functional requirements

- **Languages:** Python (Phase 0, Mac); Swift (iOS); Kotlin (Android, later). JavaScript/TypeScript, Supabase and other services as needed.
- **Privacy:** recordings and reports are private to their owner. In Phase 2, no member can see another member's data. Recordings are sent to the AI services for analysis only; use paid API tiers so data is not used for model training.
- **Consent:** in Phase 2, remind users to get permission before recording other people (e.g. audience members in a club meeting), and say which services recordings are sent to.
- **Usage display:** show the model used and the number of tokens consumed per evaluation (no dollar cost). This may be hidden for the trial.
- **Robustness:** support common formats (MP4, MOV, M4A, MP3, WAV). A 7-minute speech is the typical case; up to 16 minutes is supported (§6.1).
- **Turnaround:** target under 5 minutes from the end of recording to report for a 7-minute speech.

## 10. Phasing

| Phase | Platform | Scope |
| --- | --- | --- |
| Phase 0 — Proof of concept | Mac | Import a recording, evaluate, show the report, minimal front end; tune prompts and metrics on the owner's speeches; front end is a local browser page |
| Phase 1 — Personal | iOS | Single user (owner): in-app recording with timing lights, import from Photos/Files, storage buffer with Keep and naming, evaluation, report, follow-up chat, history and trends |
| Phase 2 — Club members | iOS | User accounts, private per-user data, simple onboarding, guidance on how to record a speech well |
| Later | Android, then others | Android app (Kotlin); side-by-side video playback with annotations; export of a report as PDF; optional sharing with a member's own human evaluator; timing lights for speech lengths other than 5–7 minutes |

## 11. Success criteria

**Phase 0:**
- A recording imported on the Mac produces a complete report covering §5.
- Filler-word and repeated-word counts are within about 10% of a careful manual count on three test speeches.
- Timing (including t = 0) is accurate to within a few seconds.

**Phase 1:**
- The owner judges the feedback specific and useful on at least three of their own speeches, including at least one delivered club speech.
- Timing lights display correctly during in-app recording, and recording stops at 16:00.
- The storage buffer, Keep flag and deletion behave as in §6.2.
- Re-evaluating a speech with an updated prompt works without re-recording.

## 12. Open questions

1. **Cloud layer:** confirm the proposal in §7: no app server; API keys held by a thin layer such as a Supabase Edge Function (from Phase 2, or from Phase 1).
2. **Transcription model:** choose a speech-to-text service that keeps filler words and gives word-level timestamps; test it in Phase 0.
3. **Gemini model:** confirm the exact model identifier and its video length and file-size limits before implementation.
4. **Report format:** on-screen only for now; PDF export is listed under Later.
5. **Accounts in Phase 2:** simple email sign-in, or sign-in with Google or Apple?
6. **Audience audio:** for home practice there is no audience; should the audience-interest section be estimated from content alone in that case, and labelled as such?
7. **Filler-word list:** confirm the default list and whether it differs by speaker.

## 13. Version history

| Version | Date | Changes |
| --- | --- | --- |
| 0.001 | 2026-12-20 | Initial draft |
| 0.002 | 2026-12-20 | Platforms set (Phase 0 Mac, then iOS, Android later); in-app recording plus import; timing-light toggle and 5–7 minute rules including under time and 7:30 disqualification; 16-minute recording cap; 10 GB storage buffer with Keep flag, storage display and deletion; default naming; t = 0 at first spoken word; repeated words as their own section; metrics per recording; token counts instead of cost; proposed cloud layer; Phase 0 front end decided: local browser page |
