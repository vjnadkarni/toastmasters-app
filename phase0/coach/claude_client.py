"""Claude calls: the evaluation report and the follow-up chat (requirements §7).

Requests opt into server-side refusal fallbacks: if the model declines a
request, the API re-runs it on a fallback model within the same call.
"""

from __future__ import annotations

import json
from typing import Any

import anthropic

from .schemas import REPORT_SCHEMA, normalise_report

FALLBACK_BETA = "server-side-fallback-2026-07-01"


class ClaudeError(Exception):
    pass


def _usage(message: Any) -> dict[str, int]:
    u = message.usage
    cached = (getattr(u, "cache_read_input_tokens", 0) or 0) + (getattr(u, "cache_creation_input_tokens", 0) or 0)
    return {"input_tokens": (u.input_tokens or 0) + cached, "output_tokens": u.output_tokens or 0}


def _text(message: Any) -> str:
    if message.stop_reason == "refusal":
        details = getattr(message, "stop_details", None)
        reason = getattr(details, "explanation", None) or "no reason given"
        raise ClaudeError(f"Claude declined this request ({reason}).")
    if message.stop_reason == "max_tokens":
        raise ClaudeError("Claude's answer was cut off because it reached the length limit.")
    return "".join(b.text for b in message.content if b.type == "text")


class ClaudeClient:
    def __init__(self, api_key: str | None, model: str, effort: str):
        if not api_key:
            raise ClaudeError("ANTHROPIC_API_KEY is missing from the .env file.")
        self.client = anthropic.Anthropic(api_key=api_key)
        self.model = model
        self.effort = effort

    def _call(self, **kwargs: Any) -> Any:
        try:
            with self.client.beta.messages.stream(
                model=self.model,
                betas=[FALLBACK_BETA],
                fallbacks="default",
                **kwargs,
            ) as stream:
                return stream.get_final_message()
        except anthropic.AuthenticationError as exc:
            raise ClaudeError("The Anthropic API key was rejected.") from exc
        except anthropic.RateLimitError as exc:
            raise ClaudeError("Anthropic's rate limit was reached; try again in a minute.") from exc
        except anthropic.APIStatusError as exc:
            raise ClaudeError(f"Anthropic API error {exc.status_code}: {exc.message}") from exc
        except anthropic.APIConnectionError as exc:
            raise ClaudeError("Could not reach the Anthropic API. Check the internet connection.") from exc

    def write_report(self, system_prompt: str, inputs: dict[str, Any]) -> tuple[dict[str, Any], dict[str, int]]:
        message = self._call(
            max_tokens=64_000,
            system=system_prompt,
            output_config={
                "effort": self.effort,
                "format": {"type": "json_schema", "schema": REPORT_SCHEMA},
            },
            messages=[{
                "role": "user",
                "content": "Here is everything measured and observed for this speech, as JSON:\n\n"
                + json.dumps(inputs, ensure_ascii=False),
            }],
        )
        text = _text(message)
        try:
            return normalise_report(json.loads(text)), _usage(message)
        except json.JSONDecodeError as exc:
            raise ClaudeError(f"Claude's report was not valid JSON: {exc}") from exc

    def follow_up(self, system_prompt: str, context: str, history: list[dict[str, str]]) -> tuple[str, dict[str, int]]:
        message = self._call(
            max_tokens=16_000,
            system=[
                {"type": "text", "text": system_prompt},
                # The speech context is the same on every turn, so cache it.
                {"type": "text", "text": context, "cache_control": {"type": "ephemeral"}},
            ],
            output_config={"effort": "medium"},
            messages=history,
        )
        return _text(message).strip(), _usage(message)
