"""Deepgram call: precise word timings, "um"/"uh" and repeats (requirements §7).

Requests opt out of Deepgram's Model Improvement Program, so the audio and the
transcript are not stored after the response.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import requests

URL = "https://api.deepgram.com/v1/listen"
MIME = {".m4a": "audio/mp4", ".mp3": "audio/mpeg", ".wav": "audio/wav"}


class DeepgramError(Exception):
    pass


class DeepgramClient:
    def __init__(self, api_key: str | None, model: str):
        if not api_key:
            raise DeepgramError("DEEPGRAM_API_KEY is missing from the .env file.")
        self.api_key = api_key
        self.model = model

    def transcribe(self, path: Path) -> tuple[list[dict[str, Any]], dict[str, float]]:
        """Return ([{"w", "s", "e"}, ...], usage); times are seconds from the start of the file."""
        try:
            with path.open("rb") as audio:
                response = requests.post(
                    URL,
                    params={"model": self.model, "language": "en", "filler_words": "true",
                            "punctuate": "true", "mip_opt_out": "true"},
                    headers={"Authorization": f"Token {self.api_key}",
                             "Content-Type": MIME.get(path.suffix.lower(), "application/octet-stream")},
                    data=audio,
                    timeout=(15, 600),
                )
        except requests.RequestException as exc:
            raise DeepgramError(f"Could not reach Deepgram ({type(exc).__name__}). Check the internet connection.") from exc
        if response.status_code in (401, 403):
            raise DeepgramError("The Deepgram API key was rejected.")
        if response.status_code != 200:
            raise DeepgramError(f"Deepgram error {response.status_code}: {response.text[:300]}")
        try:
            data = response.json()
            words = data["results"]["channels"][0]["alternatives"][0]["words"]
        except (ValueError, KeyError, IndexError) as exc:
            raise DeepgramError("Deepgram's answer was not in the expected format.") from exc
        return (
            [{"w": w.get("punctuated_word") or w["word"], "s": w["start"], "e": w["end"]} for w in words],
            {"audio_seconds": float(data.get("metadata", {}).get("duration") or 0)},
        )
