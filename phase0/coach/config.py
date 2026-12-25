"""Settings for the Phase 0 app.

API keys come from the repository's .env file. Only the keys this app needs are
read; other secrets in that file are never loaded into the process environment.
Any setting can be overridden with an environment variable of the same name.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import dotenv_values

PHASE0_DIR = Path(__file__).resolve().parent.parent
REPO_DIR = PHASE0_DIR.parent
PROMPTS_DIR = PHASE0_DIR / "prompts"
STATIC_DIR = PHASE0_DIR / "static"

# Timing-light rules for a conventional 5-7 minute speech (requirements §5.1).
GREEN_SECONDS = 5 * 60
YELLOW_SECONDS = 6 * 60
RED_SECONDS = 7 * 60
OVERTIME_DQ_SECONDS = 7 * 60 + 30
UNDERTIME_DQ_SECONDS = 4 * 60 + 30

SUPPORTED_EXTENSIONS = {".mp4", ".mov", ".m4v", ".m4a", ".mp3", ".wav"}


@dataclass(frozen=True)
class Settings:
    anthropic_api_key: str | None
    gemini_api_key: str | None
    deepgram_api_key: str | None
    data_dir: Path
    gemini_model: str
    deepgram_model: str
    claude_model: str
    claude_effort: str
    transcribe_prompt: str
    perceive_prompt: str
    report_prompt: str
    followup_prompt: str
    storage_limit_bytes: int
    max_recording_seconds: int
    pause_min_seconds: float
    long_pause_seconds: float
    port: int

    @property
    def recordings_dir(self) -> Path:
        return self.data_dir / "recordings"

    @property
    def db_path(self) -> Path:
        return self.data_dir / "coach.db"


def _get(env: dict[str, str | None], name: str, default: str) -> str:
    value = os.environ.get(name) or env.get(name)
    return value if value not in (None, "") else default


def load_settings() -> Settings:
    env = dotenv_values(REPO_DIR / ".env")
    data_dir = Path(_get(env, "COACH_DATA_DIR", str(PHASE0_DIR / "data"))).expanduser()
    return Settings(
        anthropic_api_key=os.environ.get("ANTHROPIC_API_KEY") or env.get("ANTHROPIC_API_KEY"),
        gemini_api_key=os.environ.get("GEMINI_API_KEY") or env.get("GEMINI_API_KEY"),
        deepgram_api_key=os.environ.get("DEEPGRAM_API_KEY") or env.get("DEEPGRAM_API_KEY"),
        data_dir=data_dir,
        gemini_model=_get(env, "COACH_GEMINI_MODEL", "gemini-3.8-flash"),
        deepgram_model=_get(env, "COACH_DEEPGRAM_MODEL", "nova-3"),
        claude_model=_get(env, "COACH_CLAUDE_MODEL", "claude-opus-5-6"),
        claude_effort=_get(env, "COACH_CLAUDE_EFFORT", "medium"),
        transcribe_prompt=_get(env, "COACH_TRANSCRIBE_PROMPT", "transcribe_v2"),
        perceive_prompt=_get(env, "COACH_PERCEIVE_PROMPT", "perceive_v1"),
        report_prompt=_get(env, "COACH_REPORT_PROMPT", "report_v1"),
        followup_prompt=_get(env, "COACH_FOLLOWUP_PROMPT", "followup_v1"),
        storage_limit_bytes=int(float(_get(env, "COACH_STORAGE_LIMIT_GB", "10")) * 1_000_000_000),
        max_recording_seconds=int(_get(env, "COACH_MAX_RECORDING_SECONDS", str(16 * 60))),
        pause_min_seconds=float(_get(env, "COACH_PAUSE_MIN_SECONDS", "0.5")),
        long_pause_seconds=float(_get(env, "COACH_LONG_PAUSE_SECONDS", "2.0")),
        port=int(_get(env, "COACH_PORT", "8765")),
    )


def read_prompt(version: str) -> str:
    """Prompts are versioned files in phase0/prompts, e.g. report_v1.md."""
    return (PROMPTS_DIR / f"{version}.md").read_text(encoding="utf-8")
