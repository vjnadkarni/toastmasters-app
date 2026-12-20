"""The recording storage buffer (requirements §6.2).

Recordings live in data/recordings/<id>/. Only the recording files count toward
the limit and are ever removed by the buffer; the transcript, metrics, report
and chat stay in the database so the history keeps growing.
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

from .db import Database, now_iso


class StorageFull(Exception):
    pass


class KeptRecording(Exception):
    pass


def recording_dir(recordings_root: Path, recording_id: int) -> Path:
    return recordings_root / str(recording_id)


def stored_bytes(rec: dict[str, Any]) -> int:
    if rec.get("file_deleted_at"):
        return 0
    return int(rec.get("original_size_bytes") or 0) + int(rec.get("analysis_size_bytes") or 0)


def usage(db: Database, limit_bytes: int) -> dict[str, Any]:
    rows = db.all(
        "SELECT id, name, keep, original_size_bytes, analysis_size_bytes, file_deleted_at, recorded_at "
        "FROM recordings ORDER BY recorded_at DESC, id DESC"
    )
    items = [
        {"id": r["id"], "name": r["name"], "keep": bool(r["keep"]), "bytes": stored_bytes(r),
         "file_present": not r["file_deleted_at"], "recorded_at": r["recorded_at"]}
        for r in rows
    ]
    used = sum(i["bytes"] for i in items)
    return {"used_bytes": used, "limit_bytes": limit_bytes, "free_bytes": max(0, limit_bytes - used), "recordings": items}


def plan_eviction(db: Database, limit_bytes: int, incoming_bytes: int) -> list[dict[str, Any]]:
    """Which recordings' files must go so an incoming file fits.

    Oldest first, never a kept one. Raises StorageFull if kept recordings
    alone leave no room.
    """
    rows = db.all(
        "SELECT * FROM recordings WHERE file_deleted_at IS NULL ORDER BY recorded_at ASC, id ASC"
    )
    used = sum(stored_bytes(r) for r in rows)
    need = used + incoming_bytes - limit_bytes
    victims: list[dict[str, Any]] = []
    for r in rows:
        if need <= 0:
            break
        if r["keep"] or r["status"] in ("queued", "processing"):
            continue
        victims.append(r)
        need -= stored_bytes(r)
    if need > 0:
        raise StorageFull(
            "There isn't room for this recording: the storage limit is reached and the remaining "
            "recordings are marked Keep or still being analysed. Delete a recording or turn Keep off to make room."
        )
    return victims


def delete_files(db: Database, recordings_root: Path, rec: dict[str, Any], *, force_keep: bool = False) -> None:
    """Delete a recording's files but keep everything derived from it."""
    if rec["keep"] and not force_keep:
        raise KeptRecording("This recording is marked Keep. Turn Keep off before deleting it.")
    folder = recording_dir(recordings_root, rec["id"])
    for key in ("original_path", "analysis_path"):
        if rec.get(key):
            Path(rec[key]).unlink(missing_ok=True)
    for media in folder.glob("speech_audio.*"):
        media.unlink(missing_ok=True)
    db.update("recordings", rec["id"], {
        "original_path": None, "analysis_path": None, "file_deleted_at": now_iso(),
    })


def delete_everything(db: Database, recordings_root: Path, rec: dict[str, Any]) -> None:
    """Delete the recording and all derived data (requirements §6.2, §9)."""
    if rec["keep"]:
        raise KeptRecording("This recording is marked Keep. Turn Keep off before deleting it.")
    shutil.rmtree(recording_dir(recordings_root, rec["id"]), ignore_errors=True)
    db.execute("DELETE FROM sessions WHERE id = ?", (rec["session_id"],))
