"""Merging the Deepgram and Gemini transcripts, and refusing invented ones."""

import pytest

from coach import metrics
from coach.pipeline import normalise_transcript, transcript_lines
from coach.transcript_merge import TranscriptMismatch, merge


def dg(text, start=0.0, step=0.4, length=0.3):
    return [{"w": w, "s": round(start + i * step, 2), "e": round(start + i * step + length, 2)}
            for i, w in enumerate(text.split())]


def gem(*entries, drift=5.0):
    """Entries are words, or (word, flags); times are deliberately wrong by `drift` seconds."""
    out = []
    for i, e in enumerate(entries):
        w, extra = e if isinstance(e, tuple) else (e, {})
        out.append({"w": w, "s": drift + i * 0.4, "e": drift + i * 0.4 + 0.3, "k": "word", **extra})
    return {"words": out}


def texts(words, kind=None):
    return [w["w"] for w in words if kind is None or w["k"] == kind]


def test_uses_deepgram_times_and_gemini_labels():
    words, agreement = merge(gem(("So,", {"k": "filler_likely"}), "we", "went", "home."), dg("so we went home"))
    assert agreement == 1.0
    assert texts(words) == ["So,", "we", "went", "home."]
    assert [w["s"] for w in words] == [0.0, 0.4, 0.8, 1.2]
    assert words[0]["k"] == "filler_likely"


def test_keeps_fillers_heard_by_either_service():
    g = gem("I", "was", "born", ("uh", {"k": "filler"}), "in", "a", "small", "town")
    words, _ = merge(g, dg("I um was born in a small town"))
    assert texts(words, "filler") == ["um", "uh"]


def test_um_and_uh_at_the_same_moment_count_once():
    words, _ = merge(gem("we", ("um", {"k": "filler"}), "went", "home"), dg("we uh went home"))
    assert len(texts(words, "filler")) == 1


def test_kind_of_is_one_crutch():
    likely = {"k": "filler_likely"}
    for entries in (["it", ("kind", likely), ("of", likely), "changed", "things"],
                    ["it", ("kind of", likely), "changed", "things"]):
        words, _ = merge(gem(*entries), dg("it kind of changed things"))
        assert texts(words, "filler_likely") == ["kind of"]


def test_repeat_only_deepgram_heard_is_counted():
    words, _ = merge(gem("we", "buy", "them", "a", "gift"), dg("we buy buy them a gift"))
    assert len(metrics.find_repeats(normalise_transcript({"words": words}))) == 1


def test_phrase_repeat_is_not_also_a_false_start():
    g = gem("we", "were", ("able", {"f": True}), "to", "able", "to", "afford", "it")
    words, _ = merge(g, dg("we were able to able to afford it"))
    m = metrics.compute(normalise_transcript({"words": words}), lights_on=False, audio_summary=None, eye_contact_ratio=None)
    assert (m["summary"]["repeated_word_count"], m["summary"]["false_start_count"]) == (1, 0)


def test_cut_off_word_only_gemini_heard_keeps_its_flag():
    words, _ = merge(gem("to", ("commu-", {"f": True}), "communicate", "with", "him"), dg("to communicate with him"))
    assert [w["w"] for w in words if w.get("f")] == ["commu-"]
    assert [w["s"] for w in words] == sorted(w["s"] for w in words)


def test_introduction_by_someone_else_is_dropped():
    intro = dg("please welcome our next speaker", 0.0)
    words, _ = merge(gem("Good", "evening", "fellow", "members"), intro + dg("good evening fellow members", 10.0))
    assert texts(words) == ["Good", "evening", "fellow", "members"]
    assert words[0]["s"] == 10.0


def test_opening_words_gemini_missed_are_kept():
    words, _ = merge(gem("money,", "I", "learned", "a", "lot"), dg("with money I learned a lot"))
    assert words[0]["w"] == "with"


def test_pause_before_a_gemini_only_word_does_not_hide_the_silence():
    d = dg("I stopped", 0.0) + dg("then I went on", 5.0)
    words, _ = merge(gem("I", "stopped", "there", "then", "I", "went", "on"), d)
    pauses = metrics.find_pauses(normalise_transcript({"words": words}), 0.5, 2.0)
    assert [p["long"] for p in pauses] == [True]


def test_invented_transcript_is_refused():
    g = gem(*"every morning an older couple walks past my front window wearing neon laces".split())
    with pytest.raises(TranscriptMismatch, match="different speeches"):
        merge(g, dg("with money I would like to tell you more about my upbringing"))


@pytest.mark.parametrize("g,d", [(gem(), dg("hello there")), (gem("hello"), [])])
def test_empty_transcript_is_refused(g, d):
    with pytest.raises(TranscriptMismatch, match="No speech"):
        merge(g, d)


def test_likely_filler_does_not_break_the_line():
    words, _ = merge(gem(("So,", {"k": "filler_likely"}), "we", "went", "home."), dg("so we went home"))
    assert [l["text"] for l in transcript_lines(normalise_transcript({"words": words}), 0.0)] == ["{So,?} we went home."]
