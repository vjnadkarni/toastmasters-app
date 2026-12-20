"""Gemini calls: transcription and perception (requirements §7).

Each call uploads a file with the Files API, waits until Google has processed
it, asks for JSON matching a schema, then deletes the uploaded file so the
recording doesn't stay on Google's servers longer than needed.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from google import genai
from google.genai import types

MIME = {".mp4": "video/mp4", ".m4a": "audio/mp4", ".mp3": "audio/mpeg", ".wav": "audio/wav", ".mov": "video/quicktime"}


class GeminiError(Exception):
    pass


class GeminiClient:
    def __init__(self, api_key: str | None, model: str):
        if not api_key:
            raise GeminiError("GEMINI_API_KEY is missing from the .env file.")
        self.client = genai.Client(api_key=api_key)
        self.model = model

    def _upload(self, path: Path) -> types.File:
        uploaded = self.client.files.upload(
            file=str(path), config={"mime_type": MIME.get(path.suffix.lower(), "application/octet-stream")}
        )
        deadline = time.monotonic() + 600
        while uploaded.state == types.FileState.PROCESSING:
            if time.monotonic() > deadline:
                raise GeminiError("Google took too long to process the uploaded recording.")
            time.sleep(3)
            uploaded = self.client.files.get(name=uploaded.name)
        if uploaded.state != types.FileState.ACTIVE:
            raise GeminiError(f"Google could not process the recording (state {uploaded.state}).")
        return uploaded

    def analyse(self, path: Path, prompt: str, instruction: str, schema: dict) -> tuple[dict[str, Any], dict[str, int]]:
        """Send one media file with a prompt; return (parsed JSON, token usage)."""
        uploaded = self._upload(path)
        try:
            response = self.client.models.generate_content(
                model=self.model,
                contents=[uploaded, instruction],
                config=types.GenerateContentConfig(
                    system_instruction=prompt,
                    response_mime_type="application/json",
                    response_json_schema=schema,
                    max_output_tokens=65_536,
                ),
            )
        finally:
            try:
                self.client.files.delete(name=uploaded.name)
            except Exception:  # the file expires on its own after 48 hours
                pass

        candidate = response.candidates[0] if response.candidates else None
        finish = str(getattr(candidate, "finish_reason", "")) if candidate else "NO_CANDIDATE"
        text = response.text if candidate else None
        if not text:
            raise GeminiError(f"Gemini returned no answer (finish reason: {finish}).")
        if "MAX_TOKENS" in finish:
            raise GeminiError("Gemini's answer was cut off because it was too long.")
        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            raise GeminiError(f"Gemini's answer was not valid JSON: {exc}") from exc

        meta = response.usage_metadata
        usage = {
            "input_tokens": getattr(meta, "prompt_token_count", 0) or 0,
            "output_tokens": getattr(meta, "candidates_token_count", 0) or 0,
            "thinking_tokens": getattr(meta, "thoughts_token_count", 0) or 0,
        }
        return data, usage
