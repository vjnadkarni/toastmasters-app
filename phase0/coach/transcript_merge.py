"""Combine the Deepgram and Gemini transcripts into one Ah-Counter word list.

Deepgram: precise word times, "um"/"uh" and repeated words.
Gemini:   crutch words ("so", "like"), false starts, cut-off words, readable text,
          and who is speaking (it leaves out the introducer).

The two word lists are aligned. Where they agree, the word keeps Gemini's text
and labels with Deepgram's times. A word only one of them heard is kept.

The alignment is also a safety check. On silent or damaged audio, Gemini can
invent an entire fluent speech. Two independent services don't invent the same
one, so a transcript that Deepgram doesn't support is refused.
"""

from __future__ import annotations

import re
from difflib import SequenceMatcher
from typing import Any

MIN_AGREEMENT = 0.6       # share of Gemini's words that Deepgram also heard; real speeches score above 0.9
INTRO_GAP_SECONDS = 1.5   # a break this long separates the speech from someone else's words

FILLER_SOUNDS = {"um", "uh", "ah", "er", "erm", "hmm", "mm", "mhmm", "umm", "uhh", "uhm", "hm"}
TWO_WORD_CRUTCHES = {("kind", "of"), ("sort", "of"), ("you", "know"), ("i", "mean")}


class TranscriptMismatch(Exception):
    pass


def _norm(text: str) -> str:
    return re.sub(r"[^\w']+", "", text.lower().replace("’", "'"))


def _key(text: str) -> str:
    """Alignment key: any filler sound matches any other ("um" vs "uh")."""
    n = _norm(text)
    return "<filler>" if n in FILLER_SOUNDS else n


def _gemini_tokens(raw: dict[str, Any]) -> list[dict[str, Any]]:
    """One token per spoken word; entries such as "you know" share a group and are rejoined later."""
    out = []
    for group, w in enumerate(sorted(raw.get("words", []), key=lambda x: float(x.get("s", 0)))):
        text = str(w.get("w", "")).strip()
        parts = [p for p in re.findall(r"[^\s\-–—]+[\-–—]*", text) if _norm(p)]
        start = float(w.get("s", 0))
        length = max(0.0, float(w.get("e", start)) - start)
        for i, part in enumerate(parts):
            out.append({
                "key": _key(part), "w": text if len(parts) == 1 else part, "entry": text,
                "group": group, "parts": len(parts), "len": length / len(parts), "k": w.get("k", "word"),
                "r": bool(w.get("r")) and i == 0, "f": bool(w.get("f")) and i == 0,
            })
    return out


def _deepgram_token(w: dict[str, Any]) -> dict[str, Any]:
    key = _key(w["w"])
    return {"key": key, "w": w["w"], "entry": w["w"], "group": None, "parts": 1,
            "k": "filler" if key == "<filler>" else "word", "r": False, "f": False, "s": w["s"], "e": w["e"]}


def _place(tokens: list[dict], start: float, end: float) -> list[dict]:
    """Give Gemini-only words times inside [start, end], as early as possible so a real pause stays visible."""
    room = max(0.0, end - start)
    lengths = [min(max(t["len"], 0.05), 0.6) for t in tokens]
    scale = min(1.0, room / sum(lengths)) if lengths else 1.0
    out, at = [], start
    for t, length in zip(tokens, lengths):
        out.append({**t, "s": at, "e": at + length * scale})
        at += length * scale
    return out


def _merge_block(g: list[dict], d: list[dict], before: float, after: float) -> list[dict]:
    """A stretch the two services heard differently: Gemini's words at Deepgram's times, plus Deepgram's fillers."""
    if not g:
        return [_deepgram_token(w) for w in d]
    if not d:
        return _place(g, before, after)
    fillers = [_deepgram_token(w) for w in d if _key(w["w"]) == "<filler>"]
    spoken = [w for w in d if _key(w["w"]) != "<filler>"]
    if not spoken:
        words = _place(g, d[-1]["e"], after)
    elif len(spoken) == len(g):
        words = [{**t, "s": w["s"], "e": w["e"]} for t, w in zip(g, spoken)]
    else:
        start, end = spoken[0]["s"], spoken[-1]["e"]
        step = (end - start) / len(g)
        words = [{**t, "s": start + i * step, "e": start + (i + 1) * step} for i, t in enumerate(g)]
    return sorted(words + fillers, key=lambda t: t["s"])


def _rejoin(tokens: list[dict]) -> list[dict]:
    """Rebuild multi-word entries, and count "kind of" as one crutch rather than two."""
    out: list[dict] = []
    for t in tokens:
        prev = out[-1] if out else None
        same_entry = prev and t["group"] is not None and prev["group"] == t["group"]
        crutch = (prev and prev["k"] == t["k"] == "filler_likely"
                  and (_norm(prev["w"]), _norm(t["w"])) in TWO_WORD_CRUTCHES)
        if same_entry or crutch:
            prev["w"] = f"{prev['w']}{'' if same_entry and prev['w'][-1] in '-–—' else ' '}{t['w']}"
            prev["e"] = t["e"]
        else:
            out.append(dict(t))
    return out


def _drop_false_starts_that_are_repeats(tokens: list[dict]) -> None:
    """"the, the" and "able to able to" are one repeat, not a repeat and a false start."""
    lexical = [t for t in tokens if t["k"] != "filler"]
    keys = [_norm(t["w"]) for t in lexical]
    for n in (1, 2, 3):
        for i in range(len(lexical) - 2 * n + 1):
            if keys[i:i + n] == keys[i + n:i + 2 * n]:
                for t in lexical[i:i + n]:
                    t["f"] = False


def merge(gemini: dict[str, Any], deepgram: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], float]:
    """Return (words in the transcript format, agreement 0-1). Raises TranscriptMismatch."""
    g = _gemini_tokens(gemini)
    d = [w for w in deepgram if _norm(w["w"])]
    if not g or not d:
        raise TranscriptMismatch("No speech could be heard in this recording. Check that it has a clear sound track.")

    ops = SequenceMatcher(None, [t["key"] for t in g], [_key(w["w"]) for w in d], autojunk=False).get_opcodes()
    agreement = sum(i2 - i1 for tag, i1, i2, _, _ in ops if tag == "equal") / len(g)
    if agreement < MIN_AGREEMENT:
        raise TranscriptMismatch(
            f"The two transcription services heard different speeches (only {agreement:.0%} of words match), "
            "so no evaluation was written. The sound may be too quiet or damaged. Try Re-analyse, or another copy of the recording."
        )

    # Gemini transcribes only the speaker. Drop Deepgram's words before and after
    # the speech when a clear break separates them (an introduction, the host).
    equal = [op for op in ops if op[0] == "equal"]
    lo, hi = equal[0][3], equal[-1][4]
    while lo > 0 and d[lo]["s"] - d[lo - 1]["e"] < INTRO_GAP_SECONDS:
        lo -= 1
    while hi < len(d) and d[hi]["s"] - d[hi - 1]["e"] < INTRO_GAP_SECONDS:
        hi += 1

    out: list[dict] = []
    for tag, i1, i2, j1, j2 in ops:
        if tag == "equal":
            out += [{**g[i], "s": d[j]["s"], "e": d[j]["e"]} for i, j in zip(range(i1, i2), range(j1, j2))]
        else:
            kept = d[max(j1, lo):min(j2, hi)]
            before = d[j1 - 1]["e"] if j1 else max(0.0, d[0]["s"] - sum(t["len"] for t in g[i1:i2]))
            after = d[j2]["s"] if j2 < len(d) else d[-1]["e"] + 0.3 * (i2 - i1)
            out += _merge_block(g[i1:i2], kept, before, after)

    out = _rejoin(out)
    _drop_false_starts_that_are_repeats(out)
    words = []
    for t in out:
        k = t["k"]
        if t["key"] == "<filler>":
            k = "filler"   # a filler sound is a filler whichever service heard it
        word = {"w": t["w"], "s": round(t["s"], 2), "e": round(max(t["s"], t["e"]), 2), "k": k}
        if t["r"]:
            word["r"] = True
        if t["f"]:
            word["f"] = True
        words.append(word)
    return words, round(agreement, 3)
