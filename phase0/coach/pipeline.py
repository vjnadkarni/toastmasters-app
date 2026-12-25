"""The evaluation pipeline (requirements §7).

1. Prepare media: a smaller analysis copy and a mono audio file.
2. Transcription by two services: Deepgram (precise times, "um", repeats), then in
   parallel Gemini (crutch words, false starts; audio) and perception (Gemini, video).
   The two transcripts are merged, and refused if they don't describe the same speech.
3. Measure: deterministic metrics in code, including pitch and volume.
4. Write the report (Claude).
Every stage's raw output is saved, so the report can be regenerated with a new
prompt without the recording.
"""

from __future__ import annotations

import json
import logging
import traceback
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import numpy as np

from . import audio_analysis, media, metrics
from .claude_client import ClaudeClient
from .config import Settings, read_prompt
from .db import Database, now_iso
from .deepgram_client import DeepgramClient
from .gemini_client import GeminiClient
from .metrics import fmt_ts
from .schemas import PERCEPTION_SCHEMA, REPORT_SECTIONS, TRANSCRIPT_SCHEMA
from .storage import recording_dir
from .transcript_merge import merge

log = logging.getLogger("coach.pipeline")


# ---- normalising model output ------------------------------------------------


def normalise_transcript(raw: dict[str, Any]) -> list[dict[str, Any]]:
    words = []
    for w in raw.get("words", []):
        text = str(w.get("w", "")).strip()
        if not text:
            continue
        start = float(w.get("s", 0))
        end = max(start, float(w.get("e", start)))
        kind = w.get("k", "word")
        words.append({
            "text": text,
            "start": start,
            "end": end,
            "kind": kind if kind in ("word", "filler", "filler_likely") else "word",
            "repeated": bool(w.get("r", False)),
            "false_start": bool(w.get("f", False)),
        })
    words.sort(key=lambda x: x["start"])
    return words


def eye_contact_ratio(perception: dict[str, Any] | None) -> float | None:
    if not perception or not perception.get("speaker_visible"):
        return None
    ratio = perception.get("eye_contact", {}).get("ratio_toward_audience")
    if ratio is None or ratio < 0:
        return None
    return round(min(1.0, float(ratio)), 2)


def shift_times(value: Any, t0: float) -> Any:
    """Copy of the perception JSON with every time converted to m:ss from t = 0."""
    if isinstance(value, dict):
        out = {}
        for k, v in value.items():
            if k in ("t", "start", "end") and isinstance(v, (int, float)):
                out[k] = round(v - t0, 2)
                out[f"{k}_ts" if k != "t" else "ts"] = fmt_ts(v - t0)
            else:
                out[k] = shift_times(v, t0)
        return out
    if isinstance(value, list):
        return [shift_times(v, t0) for v in value]
    return value


def transcript_lines(words: list[dict[str, Any]], t0: float, repeated: set[int] | None = None) -> list[dict[str, Any]]:
    """Group words into readable lines, breaking at pauses and sentence ends."""
    repeated = repeated or set()
    lines: list[dict[str, Any]] = []
    current: list[str] = []
    line_start = None
    prev_end = None
    for i, w in enumerate(words):
        gap = w["start"] - prev_end if prev_end is not None else 0
        if current and (gap >= 0.8 or len(current) >= 18):
            lines.append({"t": round(line_start - t0, 2), "ts": fmt_ts(line_start - t0), "text": " ".join(current)})
            current, line_start = [], None
        if line_start is None:
            line_start = w["start"]
        token = w["text"]
        if w["kind"] == "filler":
            token = "{" + token + "}"
        elif w["kind"] == "filler_likely":
            token = "{" + token + "?}"
        if i in repeated:
            token = f"[[{token}]]"
        if w.get("false_start"):
            token = "~" + token
        current.append(token)
        prev_end = w["end"]
        if w["text"].rstrip("\"'”’").endswith((".", "?", "!")):
            lines.append({"t": round(line_start - t0, 2), "ts": fmt_ts(line_start - t0), "text": " ".join(current)})
            current, line_start = [], None
    if current:
        lines.append({"t": round(line_start - t0, 2), "ts": fmt_ts(line_start - t0), "text": " ".join(current)})
    return lines


# ---- report text ------------------------------------------------------------------


def render_report_text(r: dict[str, Any]) -> str:
    """Readable plain-text version of the structured report."""
    out: list[str] = []
    s = r.get("summary", {})
    out += ["# Evaluation", "", f"**Central message:** {r.get('central_message', '')}", "", "## Commend"]
    out += [f"- {c}" for c in s.get("commend_opening", [])]
    out += ["", "## Recommend"]
    out += [f"{i}. **{x.get('title', '')}** — {x.get('detail', '')}" for i, x in enumerate(s.get("recommend", []), 1)]
    out += ["", "## Commend", s.get("commend_closing", "")]
    if s.get("goals"):
        out += ["", "## Your goals"]
        out += [f"- {g['goal']}: **{g['met']}** — {g['evidence']}" for g in s["goals"]]
    for key, title in REPORT_SECTIONS:
        section = r.get(key) or {}
        if key == "audience_interest" and r.get("audience_estimated_from_content_only"):
            title += " (estimated from content only)"
        out += ["", f"## {title}", section.get("assessment", "")]
        out += [f"- {p['ts'] + ' ' if p.get('ts') else ''}{p.get('text', '')}" for p in section.get("points", [])]
    if r.get("pathways_fit"):
        out += ["", "## Pathways project fit", r["pathways_fit"]]
    return "\n".join(out).strip() + "\n"


# ---- the pipeline ----------------------------------------------------------------


class Pipeline:
    def __init__(self, settings: Settings, db: Database):
        self.settings = settings
        self.db = db

    def _stage(self, recording_id: int, stage: str) -> None:
        self.db.update("recordings", recording_id, {"status": "processing", "stage": stage, "error": None})

    def _fail(self, recording_id: int, exc: Exception) -> None:
        log.error("recording %s failed: %s\n%s", recording_id, exc, traceback.format_exc())
        self.db.update("recordings", recording_id, {"status": "failed", "error": str(exc)})

    # Full analysis from the recording file.
    def process(self, recording_id: int) -> None:
        try:
            self._process(recording_id)
        except Exception as exc:  # noqa: BLE001 - every failure is shown to the user
            self._fail(recording_id, exc)

    def _process(self, recording_id: int) -> None:
        s = self.settings
        rec = self.db.recording(recording_id)
        if not rec or not rec.get("original_path"):
            raise RuntimeError("The recording file is no longer stored, so it can't be re-analysed.")
        folder = recording_dir(s.recordings_dir, recording_id)
        original = Path(rec["original_path"])

        self._stage(recording_id, "Preparing the recording")
        info = media.probe(original)
        analysis = media.make_analysis_copy(original, folder / "analysis", info.has_video)
        speech_audio = media.extract_speech_audio(original, folder / "speech_audio.m4a")
        self.db.update("recordings", recording_id, {
            "analysis_path": str(analysis), "analysis_size_bytes": analysis.stat().st_size,
            "duration_seconds": info.duration_seconds,
            "media_type": "video" if info.has_video else "audio",
        })

        self._stage(recording_id, "Transcribing and watching the speech")
        # Deepgram takes seconds, so it goes first: a silent recording stops here,
        # before it reaches Gemini, which can invent a speech when it hears nothing.
        deepgram_words, d_usage = DeepgramClient(s.deepgram_api_key, s.deepgram_model).transcribe(speech_audio)
        self.db.record_usage(recording_id, "transcription", s.deepgram_model, d_usage)
        if not deepgram_words:
            raise RuntimeError("No speech could be heard in this recording. Check that it has a clear sound track.")
        gemini = GeminiClient(s.gemini_api_key, s.gemini_model)
        duration_note = f"The recording is {info.duration_seconds:.1f} seconds long."
        with ThreadPoolExecutor(max_workers=3) as pool:
            f_transcript = pool.submit(
                gemini.analyse, speech_audio, read_prompt(s.transcribe_prompt),
                f"Transcribe this speech. {duration_note}", TRANSCRIPT_SCHEMA,
            )
            f_perception = pool.submit(
                gemini.analyse, analysis, read_prompt(s.perceive_prompt),
                f"Observe the speaker's delivery in this recording. {duration_note}"
                + ("" if info.has_video else " This recording is audio only."),
                PERCEPTION_SCHEMA,
            )
            f_audio = pool.submit(lambda: audio_analysis.analyse(media.load_pcm(speech_audio)))
            transcript_raw, t_usage = f_transcript.result()
            perception_raw, p_usage = f_perception.result()
            track = f_audio.result()

        self.db.record_usage(recording_id, "transcription", s.gemini_model, t_usage)
        self.db.record_usage(recording_id, "perception", s.gemini_model, p_usage)
        merged, agreement = merge(transcript_raw, deepgram_words)  # raises if they heard different speeches
        self.db.insert("transcripts", {
            "recording_id": recording_id, "model_name": f"{s.deepgram_model} + {s.gemini_model}",
            "prompt_version": s.transcribe_prompt,
            "raw_json": json.dumps({
                "words": merged, "agreement": agreement,
                "sources": {"gemini": transcript_raw, "deepgram": deepgram_words},
            }),
            "created_at": now_iso(),
        })
        self.db.insert("perception_results", {
            "recording_id": recording_id, "model_name": s.gemini_model,
            "prompt_version": s.perceive_prompt, "raw_json": json.dumps(perception_raw), "created_at": now_iso(),
        })
        np.savez_compressed(folder / "audio_track.npz", **{k: np.asarray(v) for k, v in track.items()})
        speech_audio.unlink(missing_ok=True)

        self._stage(recording_id, "Measuring")
        self.measure(recording_id, reset_start=True)

        self._stage(recording_id, "Writing the evaluation")
        self._write_report(recording_id)
        self.db.update("recordings", recording_id, {"status": "done", "stage": None, "error": None})

    # Metrics only; used after analysis and when t = 0 is adjusted.
    def measure(self, recording_id: int, reset_start: bool = False) -> dict[str, Any]:
        s = self.settings
        rec = self.db.recording(recording_id)
        t_row = self.db.latest("transcripts", recording_id)
        p_row = self.db.latest("perception_results", recording_id)
        if not t_row:
            raise RuntimeError("There is no transcript to measure.")
        words = normalise_transcript(json.loads(t_row["raw_json"]))
        perception = json.loads(p_row["raw_json"]) if p_row else None
        if not words:
            raise RuntimeError("No speech was found in the recording.")

        t0 = metrics.speech_start(words)
        if not reset_start and rec.get("speech_start_adjusted") and rec.get("speech_start_seconds") is not None:
            t0 = float(rec["speech_start_seconds"])
        end = words[-1]["end"]

        audio_summary = None
        track_file = recording_dir(s.recordings_dir, recording_id) / "audio_track.npz"
        if track_file.exists():
            with np.load(track_file) as data:
                track = {k: data[k] for k in data.files}
            audio_summary = audio_analysis.summarise(track, t0, end)

        m = metrics.compute(
            words,
            lights_on=bool(rec["timing_lights_on"]),
            audio_summary=audio_summary,
            eye_contact_ratio=eye_contact_ratio(perception),
            pause_min_s=s.pause_min_seconds,
            long_pause_s=s.long_pause_seconds,
            t0_override=t0,
        )
        self.db.save_metrics(recording_id, m)
        updates: dict[str, Any] = {"speech_start_seconds": t0}
        if reset_start:
            updates["speech_start_adjusted"] = 0
        self.db.update("recordings", recording_id, updates)
        return m

    def _report_inputs(self, recording_id: int) -> tuple[dict[str, Any], int | None, int | None, str]:
        rec = self.db.recording(recording_id)
        t_row = self.db.latest("transcripts", recording_id)
        p_row = self.db.latest("perception_results", recording_id)
        m_row = self.db.one("SELECT details_json FROM metrics WHERE recording_id = ?", (recording_id,))
        if not t_row or not m_row:
            raise RuntimeError("The transcript and metrics are needed before a report can be written.")
        m = json.loads(m_row["details_json"])
        t0 = m["summary"]["speech_start_seconds"]
        words = [w for w in normalise_transcript(json.loads(t_row["raw_json"])) if w["end"] >= t0]
        repeated = set(metrics.find_repeats(words))
        lines = transcript_lines(words, t0, repeated)
        perception = shift_times(json.loads(p_row["raw_json"]), t0) if p_row else None

        compact_metrics = {k: v for k, v in m.items() if k != "vocal"}
        compact_metrics["vocal"] = {k: v for k, v in m["vocal"].items() if k != "pitch_curve"}
        inputs = {
            "speech": {
                "title": rec["title"],
                "pathways_path": rec["pathways_path"] or None,
                "pathways_project": rec["pathways_project"] or None,
                "speech_type": rec["speech_type"],
                "timing_lights_on": bool(rec["timing_lights_on"]),
                "media_type": rec["media_type"],
                "speaker_goals": rec["speaker_goals"] or None,
                "speaker_notes": rec["notes_text"] or None,
            },
            "metrics": compact_metrics,
            "transcript": "\n".join(f"[{l['ts']}] {l['text']}" for l in lines),
            "observations": perception,
        }
        transcript_text = inputs["transcript"]
        return inputs, (t_row["id"] if t_row else None), (p_row["id"] if p_row else None), transcript_text

    def _write_report(self, recording_id: int) -> int:
        s = self.settings
        inputs, transcript_id, perception_id, _ = self._report_inputs(recording_id)
        claude = ClaudeClient(s.anthropic_api_key, s.claude_model, s.claude_effort)
        report, usage = claude.write_report(read_prompt(s.report_prompt), inputs)
        self.db.record_usage(recording_id, "report", s.claude_model, usage)
        return self.db.insert("reports", {
            "recording_id": recording_id, "transcript_id": transcript_id, "perception_result_id": perception_id,
            "model_name": s.claude_model, "prompt_version": s.report_prompt,
            "report_json": json.dumps(report), "report_text": render_report_text(report), "created_at": now_iso(),
        })

    # Regenerate only the report from saved results (works after the video is deleted).
    def regenerate_report(self, recording_id: int) -> None:
        try:
            self._stage(recording_id, "Rewriting the evaluation")
            self.measure(recording_id)
            self._write_report(recording_id)
            self.db.update("recordings", recording_id, {"status": "done", "stage": None, "error": None})
        except Exception as exc:  # noqa: BLE001
            self._fail(recording_id, exc)

    def follow_up(self, recording_id: int, question: str) -> str:
        s = self.settings
        report = self.db.latest("reports", recording_id)
        if not report:
            raise RuntimeError("There is no evaluation yet to ask about.")
        inputs, _, _, _ = self._report_inputs(recording_id)
        context = (
            "SPEECH DETAILS, METRICS, TRANSCRIPT AND OBSERVATIONS (JSON):\n"
            + json.dumps(inputs, ensure_ascii=False)
            + "\n\nYOUR WRITTEN EVALUATION:\n" + report["report_text"]
        )
        history = [
            {"role": r["role"], "content": r["content"]}
            for r in self.db.all("SELECT role, content FROM followups WHERE report_id = ? ORDER BY id", (report["id"],))
        ]
        history.append({"role": "user", "content": question})
        claude = ClaudeClient(s.anthropic_api_key, s.claude_model, s.claude_effort)
        answer, usage = claude.follow_up(read_prompt(s.followup_prompt), context, history)
        self.db.record_usage(recording_id, "follow_up", s.claude_model, usage)
        self.db.insert("followups", {"report_id": report["id"], "role": "user", "content": question, "created_at": now_iso()})
        self.db.insert("followups", {"report_id": report["id"], "role": "assistant", "content": answer, "created_at": now_iso()})
        return answer
