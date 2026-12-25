"""SQLite storage, following the data model in requirements §8.

Phase 0 has a single user, so there is no users table yet. Each upload creates
one speech session with one recording.
"""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (
    id INTEGER PRIMARY KEY,
    title TEXT NOT NULL,
    pathways_path TEXT,
    pathways_project TEXT,
    speech_type TEXT NOT NULL DEFAULT 'rehearsal',      -- rehearsal | delivered
    timing_lights_on INTEGER NOT NULL DEFAULT 1,
    target_min_seconds INTEGER,
    target_max_seconds INTEGER,
    speaker_goals TEXT,
    notes_text TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS recordings (
    id INTEGER PRIMARY KEY,
    session_id INTEGER NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    source TEXT NOT NULL,                  -- in_app | photos | files
    media_type TEXT NOT NULL,              -- video | audio
    original_filename TEXT,
    original_path TEXT,                    -- null once the file is deleted
    original_size_bytes INTEGER NOT NULL DEFAULT 0,
    analysis_path TEXT,                    -- smaller copy used for analysis and playback
    analysis_size_bytes INTEGER NOT NULL DEFAULT 0,
    duration_seconds REAL,
    speech_start_seconds REAL,             -- t = 0, the first spoken word
    speech_start_adjusted INTEGER NOT NULL DEFAULT 0,
    keep INTEGER NOT NULL DEFAULT 0,
    recorded_at TEXT NOT NULL,
    file_deleted_at TEXT,
    status TEXT NOT NULL DEFAULT 'queued', -- queued | processing | done | failed
    stage TEXT,
    error TEXT
);

CREATE TABLE IF NOT EXISTS transcripts (
    id INTEGER PRIMARY KEY,
    recording_id INTEGER NOT NULL REFERENCES recordings(id) ON DELETE CASCADE,
    model_name TEXT NOT NULL,
    prompt_version TEXT NOT NULL,
    raw_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS perception_results (
    id INTEGER PRIMARY KEY,
    recording_id INTEGER NOT NULL REFERENCES recordings(id) ON DELETE CASCADE,
    model_name TEXT NOT NULL,
    prompt_version TEXT NOT NULL,
    raw_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS metrics (
    id INTEGER PRIMARY KEY,
    recording_id INTEGER NOT NULL UNIQUE REFERENCES recordings(id) ON DELETE CASCADE,
    total_seconds REAL,
    timing_status TEXT,
    under_time INTEGER,
    over_time INTEGER,
    words_per_minute REAL,
    filler_count INTEGER,
    filler_per_minute REAL,
    filler_likely_count INTEGER,
    repeated_word_count INTEGER,
    false_start_count INTEGER,
    pause_count INTEGER,
    avg_pause_seconds REAL,
    pitch_variation REAL,
    volume_variation REAL,
    eye_contact_ratio REAL,
    details_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS reports (
    id INTEGER PRIMARY KEY,
    recording_id INTEGER NOT NULL REFERENCES recordings(id) ON DELETE CASCADE,
    transcript_id INTEGER REFERENCES transcripts(id),
    perception_result_id INTEGER REFERENCES perception_results(id),
    model_name TEXT NOT NULL,
    prompt_version TEXT NOT NULL,
    report_json TEXT NOT NULL,
    report_text TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS followups (
    id INTEGER PRIMARY KEY,
    report_id INTEGER NOT NULL REFERENCES reports(id) ON DELETE CASCADE,
    role TEXT NOT NULL,                    -- user | assistant
    content TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS model_usage (
    id INTEGER PRIMARY KEY,
    recording_id INTEGER NOT NULL REFERENCES recordings(id) ON DELETE CASCADE,
    stage TEXT NOT NULL,                   -- transcription | perception | report | follow_up
    model_name TEXT NOT NULL,
    input_tokens INTEGER NOT NULL DEFAULT 0,
    output_tokens INTEGER NOT NULL DEFAULT 0,
    thinking_tokens INTEGER NOT NULL DEFAULT 0,
    audio_seconds REAL,                    -- for services measured by audio length (Deepgram)
    created_at TEXT NOT NULL
);
"""


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Database:
    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as conn:
            conn.executescript(SCHEMA)
            # Databases created before Deepgram was added lack this column.
            if "audio_seconds" not in {r["name"] for r in conn.execute("PRAGMA table_info(model_usage)")}:
                conn.execute("ALTER TABLE model_usage ADD COLUMN audio_seconds REAL")

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.path, timeout=30)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    # ---- generic helpers -------------------------------------------------

    def insert(self, table: str, values: dict[str, Any]) -> int:
        cols = ", ".join(values)
        marks = ", ".join("?" for _ in values)
        with self.connect() as conn:
            cur = conn.execute(f"INSERT INTO {table} ({cols}) VALUES ({marks})", list(values.values()))
            return int(cur.lastrowid)

    def update(self, table: str, row_id: int, values: dict[str, Any]) -> None:
        sets = ", ".join(f"{k} = ?" for k in values)
        with self.connect() as conn:
            conn.execute(f"UPDATE {table} SET {sets} WHERE id = ?", [*values.values(), row_id])

    def one(self, sql: str, params: tuple = ()) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute(sql, params).fetchone()
            return dict(row) if row else None

    def all(self, sql: str, params: tuple = ()) -> list[dict[str, Any]]:
        with self.connect() as conn:
            return [dict(r) for r in conn.execute(sql, params).fetchall()]

    def execute(self, sql: str, params: tuple = ()) -> None:
        with self.connect() as conn:
            conn.execute(sql, params)

    # ---- domain helpers --------------------------------------------------

    def recording(self, recording_id: int) -> dict[str, Any] | None:
        return self.one(
            """SELECT r.*, s.title, s.pathways_path, s.pathways_project, s.speech_type,
                      s.timing_lights_on, s.target_min_seconds, s.target_max_seconds,
                      s.speaker_goals, s.notes_text
               FROM recordings r JOIN sessions s ON s.id = r.session_id
               WHERE r.id = ?""",
            (recording_id,),
        )

    def latest(self, table: str, recording_id: int) -> dict[str, Any] | None:
        return self.one(
            f"SELECT * FROM {table} WHERE recording_id = ? ORDER BY id DESC LIMIT 1", (recording_id,)
        )

    def record_usage(self, recording_id: int, stage: str, model: str, usage: dict[str, Any]) -> None:
        self.insert(
            "model_usage",
            {
                "recording_id": recording_id,
                "stage": stage,
                "model_name": model,
                "input_tokens": usage.get("input_tokens", 0),
                "output_tokens": usage.get("output_tokens", 0),
                "thinking_tokens": usage.get("thinking_tokens", 0),
                "audio_seconds": usage.get("audio_seconds"),
                "created_at": now_iso(),
            },
        )

    def save_metrics(self, recording_id: int, m: dict[str, Any]) -> None:
        summary = m["summary"]
        values = {
            "recording_id": recording_id,
            "total_seconds": summary["total_seconds"],
            "timing_status": summary["timing_status"],
            "under_time": int(summary["under_time"]),
            "over_time": int(summary["over_time"]),
            "words_per_minute": summary["words_per_minute"],
            "filler_count": summary["filler_count"],
            "filler_per_minute": summary["filler_per_minute"],
            "filler_likely_count": summary["filler_likely_count"],
            "repeated_word_count": summary["repeated_word_count"],
            "false_start_count": summary["false_start_count"],
            "pause_count": summary["pause_count"],
            "avg_pause_seconds": summary["avg_pause_seconds"],
            "pitch_variation": summary["pitch_variation_semitones"],
            "volume_variation": summary["volume_variation_db"],
            "eye_contact_ratio": summary["eye_contact_ratio"],
            "details_json": json.dumps(m),
            "created_at": now_iso(),
        }
        with self.connect() as conn:
            conn.execute("DELETE FROM metrics WHERE recording_id = ?", (recording_id,))
            cols = ", ".join(values)
            marks = ", ".join("?" for _ in values)
            conn.execute(f"INSERT INTO metrics ({cols}) VALUES ({marks})", list(values.values()))
