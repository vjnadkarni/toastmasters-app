"""JSON schemas the models must answer in.

Gemini times are seconds from the start of the recording (numbers), so code can
convert them to t = 0 exactly. Claude writes minutes:seconds from t = 0, which
it is given in its inputs.
"""

from __future__ import annotations

# ---- Gemini: transcription -----------------------------------------------

TRANSCRIPT_SCHEMA = {
    "type": "object",
    "properties": {
        "language": {"type": "string"},
        "words": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "w": {"type": "string", "description": "the word exactly as spoken"},
                    "s": {"type": "number", "description": "start, seconds from start of recording"},
                    "e": {"type": "number", "description": "end, seconds from start of recording"},
                    "k": {"type": "string", "enum": ["word", "filler", "filler_likely"]},
                    "r": {"type": "boolean", "description": "true if this word repeats the previous word"},
                    "f": {"type": "boolean", "description": "true if this word begins a false start"},
                },
                "required": ["w", "s", "e", "k"],
            },
        },
    },
    "required": ["words"],
}

# ---- Gemini: perception ----------------------------------------------------

_MOMENT = {
    "type": "object",
    "properties": {"t": {"type": "number"}, "note": {"type": "string"}},
    "required": ["t", "note"],
}
_SPAN = {
    "type": "object",
    "properties": {"start": {"type": "number"}, "end": {"type": "number"}},
    "required": ["start", "end"],
}

PERCEPTION_SCHEMA = {
    "type": "object",
    "properties": {
        "speaker_visible": {"type": "boolean"},
        "setting": {"type": "string", "description": "e.g. home, club meeting room, stage"},
        "eye_contact": {
            "type": "object",
            "properties": {
                "ratio_toward_audience": {"type": "number", "description": "0 to 1; share of speaking time looking at audience or camera"},
                "looking_down_segments": {"type": "array", "items": _SPAN},
                "notes": {"type": "string"},
            },
            "required": ["ratio_toward_audience", "looking_down_segments", "notes"],
        },
        "gestures": {
            "type": "object",
            "properties": {
                "per_minute_estimate": {"type": "number"},
                "purposeful_assessment": {"type": "string"},
                "repetitive_patterns": {"type": "array", "items": {"type": "string"}},
                "moments": {"type": "array", "items": _MOMENT},
            },
            "required": ["per_minute_estimate", "purposeful_assessment", "repetitive_patterns", "moments"],
        },
        "posture_movement": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "t": {"type": "number"},
                    "type": {"type": "string", "enum": ["swaying", "pacing", "hands_in_pockets", "gripping_lectern", "purposeful_movement", "other"]},
                    "note": {"type": "string"},
                },
                "required": ["t", "type", "note"],
            },
        },
        "facial_expression": {
            "type": "object",
            "properties": {"notes": {"type": "string"}, "moments": {"type": "array", "items": _MOMENT}},
            "required": ["notes", "moments"],
        },
        "audience": {
            "type": "object",
            "properties": {
                "audience_audible": {"type": "boolean"},
                "events": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "t": {"type": "number"},
                            "type": {"type": "string", "enum": ["laughter", "applause", "silence", "other"]},
                            "duration": {"type": "number"},
                            "strength": {"type": "string", "enum": ["light", "moderate", "strong"]},
                        },
                        "required": ["t", "type", "duration", "strength"],
                    },
                },
            },
            "required": ["audience_audible", "events"],
        },
        "vocal_impressions": {
            "type": "object",
            "properties": {"notes": {"type": "string"}, "rushed_moments": {"type": "array", "items": _MOMENT}},
            "required": ["notes", "rushed_moments"],
        },
    },
    "required": ["speaker_visible", "setting", "eye_contact", "gestures", "posture_movement",
                 "facial_expression", "audience", "vocal_impressions"],
}

# ---- Claude: evaluation report ---------------------------------------------
# Kept deliberately simple: Claude's structured outputs reject schemas whose
# grammar gets too large, so most sections share one shape.


def _obj(props: dict) -> dict:
    """A strict object: every property required, nothing extra."""
    return {"type": "object", "properties": props, "required": list(props), "additionalProperties": False}


_S = {"type": "string"}
_POINT = _obj({"ts": _S, "text": _S})          # ts: m:ss from t = 0, or "" if not tied to a moment
_SECTION = _obj({"assessment": _S, "points": {"type": "array", "items": _POINT}})

REPORT_SECTIONS = [
    ("timing", "Timing"),
    ("fillers", "Filler words"),
    ("repeated_words", "Repeated words and false starts"),
    ("vocal_delivery", "Vocal delivery"),
    ("body_language", "Body language and eye contact"),
    ("content_structure", "Content and structure"),
    ("audience_interest", "Audience interest"),
    ("humor", "Humor"),
    ("grammarian", "Grammarian"),
]

# Sections come back as one list (each with a name) rather than nine named
# properties: that keeps the schema's compiled grammar under Claude's limit.
# normalise_report() turns the list back into named sections.
REPORT_SCHEMA = _obj({
    "central_message": _S,
    "summary": _obj({
        "commend_opening": {"type": "array", "items": _S},
        "recommend": {"type": "array", "items": _obj({"title": _S, "detail": _S})},
        "commend_closing": _S,
        "goals": {"type": "array", "items": _obj({
            "goal": _S, "met": {"type": "string", "enum": ["yes", "partly", "no"]}, "evidence": _S,
        })},
    }),
    "sections": {"type": "array", "items": _obj({
        "name": {"type": "string", "enum": [key for key, _ in REPORT_SECTIONS]},
        "assessment": _S,
        "points": {"type": "array", "items": _POINT},
    })},
    "audience_estimated_from_content_only": {"type": "boolean"},
    "engagement_curve": {"type": "array", "items": _obj({"ts": _S, "level": {"type": "integer"}})},
    "pathways_fit": _S,
})


def normalise_report(raw: dict) -> dict:
    """Turn the sections list into one named entry per section, in a fixed order."""
    report = {k: v for k, v in raw.items() if k != "sections"}
    by_name = {}
    for sec in raw.get("sections", []):
        by_name.setdefault(sec.get("name"), {"assessment": sec.get("assessment", ""), "points": sec.get("points", [])})
    for key, _ in REPORT_SECTIONS:
        report[key] = by_name.get(key, {"assessment": "", "points": []})
    return report
