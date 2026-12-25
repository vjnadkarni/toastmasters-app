"""Deterministic speech metrics computed in code, not by a model (requirements §7).

Input is the word list from transcription. Each word is a dict:
    {"text": str, "start": float, "end": float,
     "kind": "word" | "filler" | "filler_likely",
     "repeated": bool, "false_start": bool}
with times in seconds from the start of the recording. Everything reported is
converted to seconds from t = 0, the first spoken word (requirements §5.0).
"""

from __future__ import annotations

import re
from collections import Counter
from typing import Any, Iterable

from . import config

STOPWORDS = set("""
a about above after again against all am an and any are as at be because been before being below between
both but by can could did do does doing down during each few for from further had has have having he her
here hers herself him himself his how i if in into is it its itself just let me more most my myself no nor
not now of off on once only or other our ours ourselves out over own same she should so some such than that
the their theirs them themselves then there these they this those through to too under until up very was we
were what when where which while who whom why will with would you your yours yourself yourselves i'm it's
that's don't i've we're you're there's can't didn't isn't wasn't won't they're let's we'll i'll
""".split())

# Words that are legitimately doubled ("had had", "that that") are not counted
# as repeats unless the transcription model itself flagged them.
LEGIT_DOUBLES = {"had", "that", "is", "do", "very", "so", "no", "bye", "ha", "knock"}


def fmt_ts(seconds: float | None) -> str:
    """Seconds from t = 0 as minutes:seconds, e.g. 187 -> '3:07'."""
    if seconds is None:
        return ""
    sign = "-" if seconds < 0 else ""
    s = int(round(abs(seconds)))
    return f"{sign}{s // 60}:{s % 60:02d}"


def default_name(dt) -> str:
    """Default recording name (requirements §6.3), e.g. 'Dec-20-2026-09-15'."""
    return dt.strftime("%b-%d-%Y-%H-%M")


def _norm(text: str) -> str:
    return re.sub(r"[^\w']+", "", text.lower())


def speech_start(words: list[dict]) -> float | None:
    """t = 0 is the start of the first spoken word, fillers included."""
    return words[0]["start"] if words else None


def timing_lights(total: float, lights_on: bool) -> dict[str, Any]:
    """Timing-light status for a 5-7 minute speech (requirements §5.1)."""
    if total < config.UNDERTIME_DQ_SECONDS:
        status = "under_time"            # disqualified: under 4:30
    elif total < config.GREEN_SECONDS:
        status = "before_green"          # qualifies, but ended before the green light
    elif total <= config.RED_SECONDS:
        status = "on_target"             # between green and red
    elif total <= config.OVERTIME_DQ_SECONDS:
        status = "after_red"             # qualifies, but ran past red
    else:
        status = "over_time"             # disqualified: over 7:30
    signals = [
        {"signal": "green", "t": config.GREEN_SECONDS, "reached": total >= config.GREEN_SECONDS},
        {"signal": "yellow", "t": config.YELLOW_SECONDS, "reached": total >= config.YELLOW_SECONDS},
        {"signal": "red", "t": config.RED_SECONDS, "reached": total >= config.RED_SECONDS},
        {"signal": "disqualified", "t": config.OVERTIME_DQ_SECONDS, "reached": total > config.OVERTIME_DQ_SECONDS},
    ]
    return {
        "lights_on": lights_on,
        "status": status,
        "under_time": status == "under_time",
        "over_time": status == "over_time",
        "signals": signals if lights_on else [],
    }


def find_repeats(words: list[dict]) -> list[int]:
    """Indexes of words that repeat the previous spoken word or phrase ("the the", "able to able to").

    Combines the transcription model's own flags with a direct check of
    consecutive words. Fillers between the two words are ignored, so
    "the, um, the" still counts.
    """
    flagged = {i for i, w in enumerate(words) if w.get("repeated")}
    prev_i = None
    for i, w in enumerate(words):
        if w["kind"] != "word":
            continue
        if prev_i is not None:
            a, b = _norm(words[prev_i]["text"]), _norm(w["text"])
            close = w["start"] - words[prev_i]["end"] < 1.5
            if a and a == b and close and a not in LEGIT_DOUBLES:
                flagged.add(i)
        prev_i = i

    # Repeated phrases of two or three words: "able to able to", "there were there were".
    lexical = [i for i, w in enumerate(words) if w["kind"] == "word"]
    keys = [_norm(words[i]["text"]) for i in lexical]
    for n in (2, 3):
        for a in range(len(lexical) - 2 * n + 1):
            first, second = keys[a:a + n], keys[a + n:a + 2 * n]
            gap = words[lexical[a + n]]["start"] - words[lexical[a + n - 1]]["end"]
            if first == second and len(set(first)) > 1 and gap < 1.5:
                flagged.add(lexical[a + n])
    return sorted(flagged)


def find_pauses(words: list[dict], min_s: float, long_s: float) -> list[dict]:
    pauses = []
    for prev, cur in zip(words, words[1:]):
        gap = cur["start"] - prev["end"]
        if gap >= min_s:
            pauses.append({
                "start": prev["end"],
                "duration": round(gap, 2),
                "long": gap >= long_s,
                "after_word": prev["text"],
            })
    return pauses


def overused_words(words: Iterable[dict], minimum: int = 5) -> list[dict]:
    counts = Counter(
        _norm(w["text"]) for w in words if w["kind"] == "word" and _norm(w["text"]) not in STOPWORDS
    )
    return [{"word": k, "count": v} for k, v in counts.most_common(10) if v >= minimum and k]


def pace_curve(words: list[dict], t0: float, end: float, window: float = 30.0) -> list[dict]:
    curve = []
    t = t0
    while t < end:
        n = sum(1 for w in words if w["kind"] == "word" and t <= w["start"] < t + window)
        span = min(window, end - t)
        if span >= 10:
            curve.append({"t": round(t - t0, 1), "wpm": round(n / span * 60, 1)})
        t += window
    return curve


def compute(
    words: list[dict],
    *,
    lights_on: bool,
    audio_summary: dict | None,
    eye_contact_ratio: float | None,
    pause_min_s: float = 0.5,
    long_pause_s: float = 2.0,
    t0_override: float | None = None,
) -> dict[str, Any]:
    """All metrics for one recording. Times in the result are seconds from t = 0."""
    words = sorted(words, key=lambda w: w["start"])
    if not words:
        raise ValueError("The transcript has no words, so nothing can be measured.")
    t0 = t0_override if t0_override is not None else speech_start(words)
    spoken = [w for w in words if w["end"] >= t0]
    end = spoken[-1]["end"]
    total = max(0.0, end - t0)
    minutes = total / 60 if total else 0

    lexical = [w for w in spoken if w["kind"] == "word"]
    fillers = [w for w in spoken if w["kind"] == "filler"]
    likely = [w for w in spoken if w["kind"] == "filler_likely"]
    repeat_idx = find_repeats(spoken)
    false_starts = [w for w in spoken if w.get("false_start")]
    pauses = find_pauses(spoken, pause_min_s, long_pause_s)

    def ev(w: dict) -> dict:
        return {"t": round(w["start"] - t0, 2), "ts": fmt_ts(w["start"] - t0), "text": w["text"]}

    filler_counts = Counter(_norm(w["text"]) for w in fillers)
    likely_counts = Counter(_norm(w["text"]) for w in likely)
    timing = timing_lights(total, lights_on)
    audio = audio_summary or {}

    summary = {
        "speech_start_seconds": round(t0, 2),
        "total_seconds": round(total, 1),
        "total_ts": fmt_ts(total),
        "timing_status": timing["status"],
        "under_time": timing["under_time"],
        "over_time": timing["over_time"],
        "word_count": len(lexical),
        "words_per_minute": round(len(lexical) / minutes, 1) if minutes else 0.0,
        "filler_count": len(fillers),
        "filler_per_minute": round(len(fillers) / minutes, 2) if minutes else 0.0,
        "filler_likely_count": len(likely),
        "repeated_word_count": len(repeat_idx),
        "false_start_count": len(false_starts),
        "pause_count": len(pauses),
        "long_pause_count": sum(p["long"] for p in pauses),
        "avg_pause_seconds": round(sum(p["duration"] for p in pauses) / len(pauses), 2) if pauses else 0.0,
        "pitch_variation_semitones": audio.get("pitch_variation_semitones"),
        "volume_variation_db": audio.get("volume_variation_db"),
        "eye_contact_ratio": eye_contact_ratio,
    }
    return {
        "summary": summary,
        "timing": timing,
        "fillers": {
            "certain": [ev(w) for w in fillers],
            "likely": [ev(w) for w in likely],
            "by_word": dict(filler_counts.most_common()),
            "likely_by_word": dict(likely_counts.most_common()),
        },
        "repeated_words": [ev(spoken[i]) for i in repeat_idx],
        "false_starts": [ev(w) for w in false_starts],
        "overused_words": overused_words(spoken),
        "pauses": [
            {**p, "start": round(p["start"] - t0, 2), "ts": fmt_ts(p["start"] - t0)} for p in pauses
        ],
        "pace_curve": pace_curve(spoken, t0, end),
        "vocal": {
            "median_pitch_hz": audio.get("median_pitch_hz"),
            "monotone_stretches": [
                {**s, "ts": fmt_ts(s["start"])} for s in audio.get("monotone_stretches", [])
            ],
            "pitch_curve": audio.get("pitch_curve", []),
            "volume_curve": audio.get("volume_curve", []),
        },
    }
