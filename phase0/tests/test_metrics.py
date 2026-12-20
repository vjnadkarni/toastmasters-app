from datetime import datetime

import numpy as np
import pytest

from coach import audio_analysis, metrics
from coach.media import SAMPLE_RATE
from coach.pipeline import normalise_transcript, shift_times, transcript_lines


def w(text, start, end=None, kind="word", repeated=False, false_start=False):
    return {"text": text, "start": start, "end": end if end is not None else start + 0.3,
            "kind": kind, "repeated": repeated, "false_start": false_start}


def test_fmt_ts():
    assert metrics.fmt_ts(0) == "0:00"
    assert metrics.fmt_ts(187) == "3:07"
    assert metrics.fmt_ts(59.6) == "1:00"
    assert metrics.fmt_ts(-3) == "-0:03"


def test_default_name_uses_month_name():
    assert metrics.default_name(datetime(2026, 12, 20, 9, 5)) == "Dec-20-2026-09-05"


@pytest.mark.parametrize("total,status", [
    (200, "under_time"), (270, "before_green"), (299, "before_green"), (300, "on_target"),
    (420, "on_target"), (421, "after_red"), (450, "after_red"), (451, "over_time"),
])
def test_timing_lights(total, status):
    result = metrics.timing_lights(total, lights_on=True)
    assert result["status"] == status
    assert result["under_time"] == (status == "under_time")
    assert result["over_time"] == (status == "over_time")
    assert [s["signal"] for s in result["signals"]] == ["green", "yellow", "red", "disqualified"]


def test_timing_lights_off_has_no_signals():
    assert metrics.timing_lights(400, lights_on=False)["signals"] == []


def test_t0_is_first_spoken_word_and_times_are_relative():
    words = [w("um", 3.0, kind="filler"), w("Hello", 3.5), w("everyone.", 4.0, 4.4)]
    m = metrics.compute(words, lights_on=True, audio_summary=None, eye_contact_ratio=None)
    assert m["summary"]["speech_start_seconds"] == 3.0
    assert m["summary"]["total_seconds"] == pytest.approx(1.4)
    assert m["fillers"]["certain"][0]["ts"] == "0:00"


def test_repeats_detected_across_a_filler_and_model_flags_kept():
    words = [w("the", 0), w("um", 0.4, kind="filler"), w("the", 0.8), w("cat", 1.2),
             w("I", 2.0), w("I", 2.3, repeated=True), w("think", 2.6)]
    assert metrics.find_repeats(words) == [2, 5]


def test_legitimate_doubles_not_counted_unless_flagged():
    words = [w("had", 0), w("had", 0.4), w("that", 1.0), w("that", 1.3, repeated=True)]
    assert metrics.find_repeats(words) == [3]


def test_repeats_far_apart_are_not_counted():
    words = [w("story", 0), w("story", 5.0)]
    assert metrics.find_repeats(words) == []


def test_counts_rates_and_pauses():
    # 60 seconds of speech: 120 words, 3 fillers, 1 likely filler, one 2.5 s pause.
    words, t = [], 0.0
    for i in range(120):
        words.append(w(f"word{i}", t, t + 0.3))
        t += 0.48
        if i == 59:
            t += 2.5
    words.insert(10, w("um", words[9]["end"] + 0.01, kind="filler"))
    words.insert(30, w("uh", words[29]["end"] + 0.01, kind="filler"))
    words.insert(50, w("so", words[49]["end"] + 0.01, kind="filler_likely"))
    words.insert(70, w("um", words[69]["end"] + 0.01, kind="filler"))
    m = metrics.compute(words, lights_on=False, audio_summary=None, eye_contact_ratio=0.7)
    s = m["summary"]
    assert s["word_count"] == 120
    assert s["filler_count"] == 3
    assert s["filler_likely_count"] == 1
    assert m["fillers"]["by_word"] == {"um": 2, "uh": 1}
    assert s["long_pause_count"] == 1
    assert s["eye_contact_ratio"] == 0.7
    assert 110 < s["words_per_minute"] < 125


def test_overused_words_skip_stopwords():
    words = [w("really", i) for i in range(6)] + [w("the", 10 + i) for i in range(8)]
    assert metrics.overused_words(words) == [{"word": "really", "count": 6}]


def test_normalise_transcript_and_lines():
    raw = {"words": [
        {"w": "Um", "s": 1.0, "e": 1.2, "k": "filler"},
        {"w": "the", "s": 1.4, "e": 1.5, "k": "word"},
        {"w": "the", "s": 1.6, "e": 1.7, "k": "word", "r": True},
        {"w": "end.", "s": 1.8, "e": 2.0, "k": "word"},
        {"w": "So", "s": 3.5, "e": 3.7, "k": "filler_likely"},
        {"w": "", "s": 4.0, "e": 4.1, "k": "word"},
    ]}
    words = normalise_transcript(raw)
    assert len(words) == 5
    lines = transcript_lines(words, 1.0, set(metrics.find_repeats(words)))
    assert lines[0] == {"t": 0.0, "ts": "0:00", "text": "{Um} the [[the]] end."}
    assert lines[1]["ts"] == "0:02" and lines[1]["text"] == "{So?}"


def test_shift_times_converts_to_t0():
    data = {"audience": {"events": [{"t": 65.0, "type": "laughter"}]}, "eye_contact": {"looking_down_segments": [{"start": 10, "end": 14}]}}
    out = shift_times(data, 5.0)
    assert out["audience"]["events"][0]["ts"] == "1:00"
    assert out["eye_contact"]["looking_down_segments"][0]["start_ts"] == "0:05"


def test_audio_analysis_finds_pitch_and_monotone():
    # 20 s of a steady 150 Hz tone: pitch found, almost no variation, flagged monotone.
    t = np.arange(20 * SAMPLE_RATE) / SAMPLE_RATE
    tone = (0.3 * np.sin(2 * np.pi * 150 * t)).astype(np.float32)
    track = audio_analysis.analyse(tone)
    summary = audio_analysis.summarise(track, 0.0, 20.0)
    assert 140 < summary["median_pitch_hz"] < 160
    assert summary["pitch_variation_semitones"] < 0.5
    assert summary["monotone_stretches"]


def test_audio_analysis_varied_pitch_is_not_monotone():
    t = np.arange(20 * SAMPLE_RATE) / SAMPLE_RATE
    freq = 150 * 2 ** (np.sin(2 * np.pi * 0.5 * t) * 0.5)   # swings +/- 6 semitones
    phase = 2 * np.pi * np.cumsum(freq) / SAMPLE_RATE
    voice = (0.3 * np.sin(phase)).astype(np.float32)
    summary = audio_analysis.summarise(audio_analysis.analyse(voice), 0.0, 20.0)
    assert summary["pitch_variation_semitones"] > 2
    assert summary["monotone_stretches"] == []


def test_normalise_report_names_every_section():
    from coach.schemas import REPORT_SECTIONS, normalise_report
    raw = {"central_message": "x", "sections": [
        {"name": "fillers", "assessment": "few", "points": [{"ts": "0:05", "text": "um"}]},
        {"name": "fillers", "assessment": "duplicate ignored", "points": []},
    ]}
    out = normalise_report(raw)
    assert "sections" not in out
    assert out["fillers"]["assessment"] == "few"
    assert all(key in out for key, _ in REPORT_SECTIONS)
    assert out["humor"] == {"assessment": "", "points": []}
