"""Mono conversion must keep the voice, even when the stereo channels cancel."""

import subprocess

import numpy as np
import pytest

from coach import media

FFMPEG = media._tool("ffmpeg")


def _make(path, pan):
    """2 s of a 220 Hz tone with the given channel layout."""
    subprocess.run(
        [FFMPEG, "-y", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=220:duration=2:sample_rate=16000",
         "-af", pan, "-c:a", "aac", "-b:a", "128k", str(path)],
        check=True,
    )
    return path


def _rms(samples):
    return float(np.sqrt(np.mean(samples.astype(np.float64) ** 2)))


@pytest.fixture
def files(tmp_path):
    return {
        "in_phase": _make(tmp_path / "in_phase.m4a", "pan=stereo|c0=c0|c1=c0"),
        "inverted": _make(tmp_path / "inverted.m4a", "pan=stereo|c0=c0|c1=-1*c0"),
        "mono": _make(tmp_path / "mono.m4a", "pan=mono|c0=c0"),
    }


def test_plain_mix_cancels_inverted_channels(files):
    left, right, mixed = media._channel_levels(files["inverted"])
    assert mixed < 0.1 * max(left, right)


@pytest.mark.parametrize("name", ["in_phase", "inverted", "mono"])
def test_speech_audio_keeps_the_signal(files, tmp_path, name):
    out = media.extract_speech_audio(files[name], tmp_path / f"{name}_speech.m4a")
    reference = _rms(media.load_pcm(files["in_phase"]))
    assert _rms(media.load_pcm(out)) > 0.7 * reference


def test_normal_files_use_the_plain_mix(files):
    assert media.mono_args(files["in_phase"]) == ["-ac", "1"]
    assert media.mono_args(files["mono"]) == ["-ac", "1"]
    assert media.mono_args(files["inverted"])[0] == "-af"


def test_analysis_copy_of_inverted_audio_is_audible(files, tmp_path):
    out = media.make_analysis_copy(files["inverted"], tmp_path / "analysis", has_video=False)
    reference = _rms(media.load_pcm(files["in_phase"]))
    assert _rms(media.load_pcm(out)) > 0.7 * reference
