# Toastmasters App — Product Requirements

**Version:** 0.001
**Status:** Draft
**Owner:** Vijay Nadkarni
**Date:** 2026-12-20
**Intended reader:** Claude Code (implementation) and the product owner

---

## 1. Summary

A personal speech-practice app that evaluates a recorded Toastmasters speech and gives specific, actionable feedback on delivery, filler words, audience interest and humor. The owner uses it first on his own speeches. Once he is satisfied with the quality of its feedback, it is offered to fellow club members for both club speeches and home practice.

The app does not replace a human Toastmasters evaluator. It gives the speaker a detailed, repeatable second opinion they can use before and after a meeting.

## 2. Goals

1. Turn a video or audio recording of a speech into a structured evaluation within a few minutes.
2. Make feedback specific: tie each observation to a timestamp in the recording.
3. Track progress over time across speeches (for example, filler words per minute falling from speech to speech).
4. Speak the language of Toastmasters: Pathways projects, timing lights, Ah-Counter, Grammarian, and the commend–recommend–commend evaluation style.

### Non-goals (v0)

- Live, real-time feedback while a speech is being delivered.
- Replacing club roles or submitting anything to Toastmasters Base Camp.
- Recording infrastructure for a club meeting room (the speaker supplies the recording).
- Social features, leaderboards or sharing between members.

## 3. Users

| User | Phase | Need |
| --- | --- | --- |
| Owner (single user) | Phase 1 | Evaluate own rehearsals and club speeches; refine the feedback quality |
| Club members | Phase 2 | Practise at home and review club speeches with private, individual results |

**Context:** club speeches are rarely recorded today (usually only for contests). Home practice recordings are therefore expected to be the most common input, at least at first.

## 4. Core user flow

1. Speaker creates a new **speech session**: title, Pathways path and project (optional), target time range (e.g. 5–7 min), and whether it is a rehearsal or a delivered speech.
2. Speaker uploads a recording (video preferred; audio-only allowed) or records directly in the app.
3. Optionally, speaker attaches the speech notes, cue card or draft text, and states their own goals for this speech (e.g. "more pauses", "use the full 7 minutes").
4. App processes the recording (see §6) and shows progress.
5. App presents the **evaluation report** (see §5).
6. Speaker can ask follow-up questions about the evaluation in a chat ("How could I make the opening stronger?").
7. The session is saved to the speaker's history for comparison with later speeches.

## 5. Evaluation report — required contents

### 5.1 Timing
- Total speaking time, compared with the target range.
- Green / yellow / red light points marked on a timeline, as a club Timer would.
- Time per section (opening, body, conclusion) where sections can be identified.

### 5.2 Filler words (Ah-Counter)
- Count and rate per minute of fillers: "um", "uh", "ah", "er", "like", "you know", "so", "basically", "actually", "right?" (list configurable).
- Each occurrence timestamped and clickable to jump to that point in the recording.
- Repeated words and false starts noted separately.

### 5.3 Vocal delivery
- Speaking pace (words per minute), with variation over the speech.
- Pauses: count, length and placement; flag key lines that were rushed with no pause after them.
- Vocal variety: pitch and volume variation; flag long monotone stretches.

### 5.4 Body language and eye contact (video only)
- Eye contact: share of time looking toward the audience or camera versus down at notes.
- Gestures: frequency and whether they appear purposeful or repetitive.
- Posture and movement: swaying, pacing, hands in pockets, gripping the lectern.
- Facial expression relative to content (e.g. smiling during a humorous line).

### 5.5 Content and structure
- Clarity of the opening, body and conclusion.
- Whether the speech has a clear central message, and a one-line statement of what the app understood it to be.
- Use of stories and anecdotes; specificity of details.
- Strength of the closing and any call to action.

### 5.6 Audience interest
- Moments likely to hold or lose attention, with reasons (a story begins, a long list of facts, a repeated point).
- If audience sound is present in the recording: laughter, applause and silence detected and timestamped.
- An overall engagement curve across the speech.

### 5.7 Humor
- Lines identified as intended humor, and whether a laugh or reaction followed (when audience audio is present).
- Timing of pauses after laugh lines.
- Note whether humor fits the speech's tone (e.g. serious closing kept free of jokes).

### 5.8 Language (Grammarian)
- Grammar slips and awkward phrasing, with suggested rewording.
- Notable word choices or phrases worth keeping.

### 5.9 Summary in Toastmasters evaluation style
- **Commend:** two or three specific strengths.
- **Recommend:** two or three specific, prioritized improvements.
- **Commend:** a closing encouragement.
- If the speaker stated goals in step 3, say explicitly whether each goal was met.

### 5.10 Pathways project fit (optional)
- If a Pathways project was selected, comment on how well the speech meets that project's stated objectives.

## 6. Processing architecture

| Stage | Component | Responsibility |
| --- | --- | --- |
| Perception | **Gemini 3.7 Flash** | Analyze the video and audio: transcript with word-level timestamps, filler words, pauses, pace, pitch and volume, eye contact, gestures, posture, facial expression, audience sounds (laughter, applause) |
| Reasoning and writing | **Claude** (LLM) | Combine perception output, the transcript, speaker notes and goals; write the evaluation report and the commend–recommend–commend summary; answer follow-up questions |
| Application | Python backend | Upload handling, job orchestration, storage, history, report rendering |

**Pipeline:**
1. Upload recording → store file → create processing job.
2. Send recording to Gemini with a structured prompt; receive **structured JSON** (schema in §7).
3. Compute deterministic metrics in Python where possible (total time, words per minute, filler rate, pause statistics) rather than trusting model arithmetic.
4. Send the perception JSON, computed metrics, notes and goals to Claude; receive the report as structured JSON plus readable text.
5. Save everything; render the report.

**Requirements:**
- Model names and API keys are configuration, not hard-coded.
- Prompts are stored as versioned files so they can be tuned without code changes.
- Each stage's raw output is saved so a report can be regenerated with improved prompts without re-uploading.

## 7. Data model (initial)

- **User:** id, name, email, created_at.
- **Speech session:** id, user_id, title, pathways_path, pathways_project, target_min_seconds, target_max_seconds, type (rehearsal | delivered), speaker_goals, notes_text, created_at.
- **Recording:** id, session_id, file_path, media_type (video | audio), duration_seconds, uploaded_at.
- **Perception result:** id, recording_id, model_name, prompt_version, raw_json, created_at.
- **Metrics:** id, session_id, total_seconds, words_per_minute, filler_count, filler_per_minute, pause_count, avg_pause_seconds, eye_contact_ratio (nullable).
- **Evaluation report:** id, session_id, model_name, prompt_version, report_json, report_text, created_at.
- **Follow-up message:** id, report_id, role (user | assistant), content, created_at.

## 8. Progress tracking

- History list of all speech sessions, newest first.
- Trend charts across sessions for: filler words per minute, words per minute, total time versus target, pause count, and eye-contact ratio.
- Side-by-side comparison of two sessions (e.g. first and second Evaluation and Feedback speeches).

## 9. Non-functional requirements

- **Language:** Python for the backend.
- **Privacy:** recordings and reports are private to their owner. In Phase 2, no member can see another member's data. Provide a way to delete a recording and all derived data.
- **Consent:** in Phase 2, remind users to get permission before recording other people (e.g. audience members in a club meeting).
- **Cost awareness:** show the approximate API cost per evaluation in an admin or debug view.
- **Robustness:** handle recordings from a phone; support common formats (MP4, MOV, M4A, MP3, WAV). A 7-minute speech is the typical case; support up to about 20 minutes.
- **Turnaround:** target under 5 minutes from upload to report for a 7-minute speech.

## 10. Phasing

| Phase | Scope |
| --- | --- |
| Phase 1 — Personal | Single user (owner); upload, evaluate, report, follow-up chat, history; tune prompts on the owner's own speeches |
| Phase 2 — Club members | User accounts, private per-user data, simple onboarding, home-practice guidance on how to record a speech well |
| Later | In-app recording, side-by-side video playback with annotations, export of a report as PDF, optional sharing with a member's own human evaluator |

## 11. Success criteria (Phase 1)

- Filler-word counts are within about 10% of a careful manual count on three test speeches.
- Timing is accurate to within a few seconds.
- The owner judges the feedback specific and useful on at least three of his own speeches, including at least one delivered club speech.
- Re-evaluating a speech with an updated prompt works without re-uploading the recording.

## 12. Open questions

1. **Platform:** web app, desktop app or mobile app for Phase 1? Where will it be hosted?
2. **Recording source:** upload only, or also record in the app from day one?
3. **Report format:** on-screen only, or also a downloadable PDF?
4. **Accounts in Phase 2:** simple email sign-in, or sign-in with Google?
5. **Storage:** local files, or cloud storage (and which provider)?
6. **Audience audio:** for home practice there is no audience; should the audience-interest section be estimated from content alone in that case, and labelled as such?
7. **Filler-word list:** confirm the default list and whether it differs by speaker.
8. **Gemini model:** confirm the exact model identifier and its video length and file-size limits before implementation.

## 13. Version history

| Version | Date | Changes |
| --- | --- | --- |
| 0.001 | 2026-12-20 | Initial draft |
