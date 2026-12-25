"""Local web server for the Phase 0 front end. Listens on this Mac only."""

from __future__ import annotations

import json
import logging
import shutil
import tempfile
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import config, media, storage
from .db import Database, now_iso
from .metrics import default_name, find_repeats, fmt_ts
from .pipeline import Pipeline, normalise_transcript, transcript_lines

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

settings = config.load_settings()
settings.recordings_dir.mkdir(parents=True, exist_ok=True)
db = Database(settings.db_path)
pipeline = Pipeline(settings, db)
jobs = ThreadPoolExecutor(max_workers=2)

# Analyses interrupted by quitting the app can't resume; mark them so they can be re-run.
db.execute(
    "UPDATE recordings SET status = 'failed', error = 'Interrupted when the app was closed. Use Re-analyse.' "
    "WHERE status IN ('queued', 'processing')"
)

app = FastAPI(title="Toastmasters Speech Coach — Phase 0")


def _get_recording(recording_id: int) -> dict[str, Any]:
    rec = db.recording(recording_id)
    if not rec:
        raise HTTPException(404, "Recording not found.")
    return rec


def _summary_row(rec: dict[str, Any]) -> dict[str, Any]:
    m = db.one("SELECT * FROM metrics WHERE recording_id = ?", (rec["id"],))
    return {
        "id": rec["id"],
        "name": rec["name"],
        "title": rec["title"],
        "speech_type": rec["speech_type"],
        "media_type": rec["media_type"],
        "recorded_at": rec["recorded_at"],
        "status": rec["status"],
        "stage": rec["stage"],
        "error": rec["error"],
        "keep": bool(rec["keep"]),
        "file_present": not rec["file_deleted_at"],
        "bytes": storage.stored_bytes(rec),
        "metrics": {k: m[k] for k in (
            "total_seconds", "timing_status", "words_per_minute", "filler_count", "filler_per_minute",
            "repeated_word_count", "pause_count", "pitch_variation", "eye_contact_ratio",
        )} if m else None,
    }


# ---- recordings --------------------------------------------------------------


@app.get("/api/recordings")
def list_recordings() -> dict[str, Any]:
    rows = db.all("SELECT id FROM recordings ORDER BY recorded_at DESC, id DESC")
    return {
        "recordings": [_summary_row(db.recording(r["id"])) for r in rows],
        "storage": storage.usage(db, settings.storage_limit_bytes),
    }


@app.get("/api/storage")
def get_storage() -> dict[str, Any]:
    return storage.usage(db, settings.storage_limit_bytes)


@app.get("/api/default-name")
def get_default_name() -> dict[str, str]:
    return {"name": default_name(datetime.now())}


@app.post("/api/recordings")
def upload_recording(
    file: UploadFile = File(...),
    name: str = Form(""),
    title: str = Form(""),
    pathways_path: str = Form(""),
    pathways_project: str = Form(""),
    speech_type: str = Form("rehearsal"),
    timing_lights_on: bool = Form(True),
    speaker_goals: str = Form(""),
    notes_text: str = Form(""),
    source: str = Form("files"),
) -> dict[str, Any]:
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in config.SUPPORTED_EXTENSIONS:
        raise HTTPException(400, "Unsupported file type. Use MP4, MOV, M4A, MP3 or WAV.")

    with tempfile.TemporaryDirectory(dir=settings.data_dir) as tmp:
        tmp_path = Path(tmp) / f"upload{suffix}"
        with tmp_path.open("wb") as out:
            shutil.copyfileobj(file.file, out, length=8 * 1024 * 1024)
        try:
            info = media.probe(tmp_path)
        except media.MediaError as exc:
            raise HTTPException(400, str(exc)) from exc
        if info.duration_seconds > settings.max_recording_seconds:
            limit = settings.max_recording_seconds // 60
            raise HTTPException(
                400,
                f"This recording is {info.duration_seconds / 60:.1f} minutes long. Recordings are limited to "
                f"{limit} minutes (the longest Pathways speeches are 15 minutes).",
            )
        size = tmp_path.stat().st_size
        # Room for the original plus the analysis copy (roughly a third of it, at most).
        try:
            victims = storage.plan_eviction(db, settings.storage_limit_bytes, int(size * 1.35))
        except storage.StorageFull as exc:
            raise HTTPException(409, str(exc)) from exc
        for victim in victims:
            storage.delete_files(db, settings.recordings_dir, victim)

        recorded = datetime.now()
        session_id = db.insert("sessions", {
            "title": title.strip() or "Untitled speech",
            "pathways_path": pathways_path.strip() or None,
            "pathways_project": pathways_project.strip() or None,
            "speech_type": speech_type if speech_type in ("rehearsal", "delivered") else "rehearsal",
            "timing_lights_on": int(timing_lights_on),
            "target_min_seconds": config.GREEN_SECONDS if timing_lights_on else None,
            "target_max_seconds": config.RED_SECONDS if timing_lights_on else None,
            "speaker_goals": speaker_goals.strip() or None,
            "notes_text": notes_text.strip() or None,
            "created_at": now_iso(),
        })
        recording_id = db.insert("recordings", {
            "session_id": session_id,
            "name": name.strip() or default_name(recorded),
            "source": source if source in ("in_app", "photos", "files") else "files",
            "media_type": "video" if info.has_video else "audio",
            "original_filename": file.filename,
            "original_size_bytes": size,
            "duration_seconds": info.duration_seconds,
            "recorded_at": recorded.isoformat(timespec="seconds"),
            "status": "queued",
            "stage": "Waiting to start",
        })
        folder = storage.recording_dir(settings.recordings_dir, recording_id)
        folder.mkdir(parents=True, exist_ok=True)
        dest = folder / f"original{suffix}"
        shutil.move(str(tmp_path), dest)
        db.update("recordings", recording_id, {"original_path": str(dest)})

    jobs.submit(pipeline.process, recording_id)
    return {"id": recording_id, "evicted": [v["name"] for v in victims]}


@app.get("/api/recordings/{recording_id}")
def get_recording(recording_id: int) -> dict[str, Any]:
    rec = _get_recording(recording_id)
    m_row = db.one("SELECT details_json FROM metrics WHERE recording_id = ?", (recording_id,))
    report = db.latest("reports", recording_id)
    t_row = db.latest("transcripts", recording_id)
    p_row = db.latest("perception_results", recording_id)
    m = json.loads(m_row["details_json"]) if m_row else None

    lines = []
    if t_row and m:
        t0 = m["summary"]["speech_start_seconds"]
        words = [w for w in normalise_transcript(json.loads(t_row["raw_json"])) if w["end"] >= t0]
        lines = transcript_lines(words, t0, set(find_repeats(words)))

    audience = []
    if p_row and m:
        t0 = m["summary"]["speech_start_seconds"]
        for e in json.loads(p_row["raw_json"]).get("audience", {}).get("events", []):
            audience.append({**e, "t": round(e["t"] - t0, 2), "ts": fmt_ts(e["t"] - t0)})

    usage = db.all(
        "SELECT stage, model_name, input_tokens, output_tokens, thinking_tokens, audio_seconds, created_at "
        "FROM model_usage WHERE recording_id = ? ORDER BY id", (recording_id,)
    )
    followups = db.all(
        "SELECT role, content, created_at FROM followups WHERE report_id = ? ORDER BY id", (report["id"],)
    ) if report else []

    return {
        "recording": {**_summary_row(rec), **{k: rec[k] for k in (
            "pathways_path", "pathways_project", "timing_lights_on", "speaker_goals", "notes_text",
            "duration_seconds", "speech_start_seconds", "speech_start_adjusted", "original_filename",
        )}},
        "metrics": m,
        "report": {
            "json": json.loads(report["report_json"]), "text": report["report_text"],
            "model": report["model_name"], "prompt_version": report["prompt_version"], "created_at": report["created_at"],
        } if report else None,
        "transcript": lines,
        "audience_events": audience,
        "usage": usage,
        "followups": followups,
    }


@app.get("/api/recordings/{recording_id}/media")
def get_media(recording_id: int) -> FileResponse:
    rec = _get_recording(recording_id)
    path = rec.get("analysis_path") or rec.get("original_path")
    if not path or not Path(path).exists():
        raise HTTPException(404, "The recording file has been deleted.")
    return FileResponse(path)


class RecordingUpdate(BaseModel):
    name: str | None = None
    keep: bool | None = None
    speech_start_seconds: float | None = None   # absolute seconds in the recording


@app.patch("/api/recordings/{recording_id}")
def update_recording(recording_id: int, body: RecordingUpdate) -> dict[str, Any]:
    rec = _get_recording(recording_id)
    changes: dict[str, Any] = {}
    if body.name is not None:
        if not body.name.strip():
            raise HTTPException(400, "The name can't be empty.")
        changes["name"] = body.name.strip()
    if body.keep is not None:
        changes["keep"] = int(body.keep)
    if changes:
        db.update("recordings", recording_id, changes)
    if body.speech_start_seconds is not None:
        if rec["status"] in ("queued", "processing"):
            raise HTTPException(409, "Wait until the analysis has finished.")
        db.update("recordings", recording_id, {
            "speech_start_seconds": max(0.0, body.speech_start_seconds), "speech_start_adjusted": 1,
        })
        pipeline.measure(recording_id)
    return {"ok": True}


@app.post("/api/recordings/{recording_id}/regenerate-report")
def regenerate_report(recording_id: int) -> dict[str, Any]:
    rec = _get_recording(recording_id)
    if rec["status"] in ("queued", "processing"):
        raise HTTPException(409, "This recording is already being analysed.")
    if not db.latest("transcripts", recording_id):
        raise HTTPException(409, "There is no saved analysis to rewrite the report from. Use Re-analyse.")
    db.update("recordings", recording_id, {"status": "queued", "stage": "Waiting to start", "error": None})
    jobs.submit(pipeline.regenerate_report, recording_id)
    return {"ok": True}


@app.post("/api/recordings/{recording_id}/reanalyse")
def reanalyse(recording_id: int) -> dict[str, Any]:
    rec = _get_recording(recording_id)
    if rec["status"] in ("queued", "processing"):
        raise HTTPException(409, "This recording is already being analysed.")
    if not rec.get("original_path"):
        raise HTTPException(409, "The recording file has been deleted, so only the report can be rewritten.")
    db.update("recordings", recording_id, {"status": "queued", "stage": "Waiting to start", "error": None})
    jobs.submit(pipeline.process, recording_id)
    return {"ok": True}


@app.delete("/api/recordings/files")
def delete_all_files() -> dict[str, Any]:
    deleted, kept = 0, 0
    for rec in db.all("SELECT * FROM recordings WHERE file_deleted_at IS NULL"):
        if rec["keep"]:
            kept += 1
            continue
        if rec["status"] in ("queued", "processing"):
            continue
        storage.delete_files(db, settings.recordings_dir, rec)
        deleted += 1
    return {"deleted": deleted, "kept": kept}


@app.delete("/api/recordings/{recording_id}/file")
def delete_file(recording_id: int) -> dict[str, Any]:
    rec = _get_recording(recording_id)
    if rec["status"] in ("queued", "processing"):
        raise HTTPException(409, "Wait until the analysis has finished.")
    try:
        storage.delete_files(db, settings.recordings_dir, rec)
    except storage.KeptRecording as exc:
        raise HTTPException(409, str(exc)) from exc
    return {"ok": True}


@app.delete("/api/recordings/{recording_id}")
def delete_recording(recording_id: int) -> dict[str, Any]:
    rec = _get_recording(recording_id)
    if rec["status"] in ("queued", "processing"):
        raise HTTPException(409, "Wait until the analysis has finished.")
    try:
        storage.delete_everything(db, settings.recordings_dir, rec)
    except storage.KeptRecording as exc:
        raise HTTPException(409, str(exc)) from exc
    return {"ok": True}


class Question(BaseModel):
    message: str


@app.post("/api/recordings/{recording_id}/followups")
def ask(recording_id: int, body: Question) -> dict[str, Any]:
    _get_recording(recording_id)
    if not body.message.strip():
        raise HTTPException(400, "Type a question first.")
    try:
        answer = pipeline.follow_up(recording_id, body.message.strip())
    except Exception as exc:  # noqa: BLE001 - shown in the chat
        raise HTTPException(502, str(exc)) from exc
    return {"answer": answer}


@app.get("/api/trends")
def trends() -> dict[str, Any]:
    rows = db.all(
        "SELECT r.id, r.name, r.recorded_at, m.total_seconds, m.words_per_minute, m.filler_per_minute, "
        "m.repeated_word_count, m.pause_count, m.eye_contact_ratio, m.pitch_variation "
        "FROM recordings r JOIN metrics m ON m.recording_id = r.id ORDER BY r.recorded_at ASC, r.id ASC"
    )
    return {"points": rows}


@app.get("/api/config")
def get_config() -> dict[str, Any]:
    return {
        "gemini_model": settings.gemini_model,
        "deepgram_model": settings.deepgram_model,
        "claude_model": settings.claude_model,
        "claude_effort": settings.claude_effort,
        "max_recording_seconds": settings.max_recording_seconds,
        "storage_limit_bytes": settings.storage_limit_bytes,
        "keys_present": {
            "gemini": bool(settings.gemini_api_key), "deepgram": bool(settings.deepgram_api_key),
            "anthropic": bool(settings.anthropic_api_key),
        },
    }


app.mount("/", StaticFiles(directory=config.STATIC_DIR, html=True), name="static")
