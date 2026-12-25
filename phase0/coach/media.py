"""Media handling with ffmpeg: probing, a smaller analysis copy, and raw audio."""

from __future__ import annotations

import json
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

import numpy as np

SAMPLE_RATE = 16_000


class MediaError(Exception):
    pass


def _tool(name: str) -> str:
    path = shutil.which(name) or (f"/opt/homebrew/bin/{name}" if Path(f"/opt/homebrew/bin/{name}").exists() else None)
    if not path:
        raise MediaError(f"{name} is not installed. Install it with: brew install ffmpeg")
    return path


@dataclass
class ProbeResult:
    duration_seconds: float
    has_video: bool
    has_audio: bool


def probe(path: Path) -> ProbeResult:
    proc = subprocess.run(
        [_tool("ffprobe"), "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)],
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        raise MediaError("This file could not be read as audio or video.")
    info = json.loads(proc.stdout or "{}")
    streams = info.get("streams", [])
    # Cover art in audio files shows up as a video stream with attached_pic set.
    has_video = any(
        s.get("codec_type") == "video" and not s.get("disposition", {}).get("attached_pic") for s in streams
    )
    has_audio = any(s.get("codec_type") == "audio" for s in streams)
    duration = float(info.get("format", {}).get("duration") or 0)
    if not has_audio:
        raise MediaError("This recording has no sound track, so the speech can't be evaluated.")
    return ProbeResult(duration_seconds=duration, has_video=has_video, has_audio=has_audio)


def _run(args: list[str]) -> None:
    proc = subprocess.run(args, capture_output=True, text=True)
    if proc.returncode != 0:
        tail = "\n".join(proc.stderr.strip().splitlines()[-5:])
        raise MediaError(f"ffmpeg failed: {tail}")


def make_analysis_copy(src: Path, dest_stem: Path, has_video: bool) -> Path:
    """A smaller copy that browsers can play and that uploads quickly.

    Video becomes 720p H.264 MP4 (phones may record 4K HEVC, which is large and
    not every browser plays). Audio becomes AAC in an M4A container.
    """
    if has_video:
        dest = dest_stem.with_suffix(".mp4")
        _run([
            _tool("ffmpeg"), "-y", "-v", "error", "-i", str(src),
            "-vf", "scale=-2:'min(720,ih)'",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "28", "-pix_fmt", "yuv420p",
            *_playback_audio_args(src),
            "-c:a", "aac", "-b:a", "96k", "-movflags", "+faststart",
            str(dest),
        ])
    else:
        dest = dest_stem.with_suffix(".m4a")
        _run([_tool("ffmpeg"), "-y", "-v", "error", "-i", str(src), "-vn", *_playback_audio_args(src),
              "-c:a", "aac", "-b:a", "96k", str(dest)])
    return dest


def _channel_levels(src: Path) -> tuple[float, float, float]:
    """RMS of the left channel, the right channel and their average (the plain mono mix)."""
    proc = subprocess.run(
        [_tool("ffmpeg"), "-v", "error", "-i", str(src), "-vn", "-ac", "2", "-ar", "8000", "-f", "f32le", "-"],
        capture_output=True,
    )
    if proc.returncode != 0:
        raise MediaError("Could not decode the audio.")
    st = np.frombuffer(proc.stdout, dtype=np.float32)
    st = st[: len(st) // 2 * 2].reshape(-1, 2).astype(np.float64)
    if not len(st):
        return 0.0, 0.0, 0.0
    rms = lambda x: float(np.sqrt(np.mean(x * x)))  # noqa: E731
    return rms(st[:, 0]), rms(st[:, 1]), rms(st.mean(axis=1))


def mono_args(src: Path) -> list[str]:
    """ffmpeg options that turn the sound track into mono without losing the voice.

    The usual mono mix averages left and right. Some cameras, microphones and
    re-encoded downloads have one channel phase-inverted; averaging then cancels
    the voice almost completely (a 30-40 dB drop), and transcription and pitch
    measurement run on near-silence. When the mix is much quieter than the
    louder channel, use that channel alone instead.
    """
    left, right, mixed = _channel_levels(src)
    loudest = max(left, right)
    if loudest > 0 and mixed < 0.5 * loudest:  # more than 6 dB lost in the mix
        return ["-af", f"pan=mono|c0={'c0' if left >= right else 'c1'}"]
    return ["-ac", "1"]


def _playback_audio_args(src: Path) -> list[str]:
    """Keep stereo for playback unless its channels cancel, in which case use mono."""
    args = mono_args(src)
    return args if args[0] == "-af" else []


def extract_speech_audio(src: Path, dest: Path) -> Path:
    """Mono AAC audio for transcription: much smaller than the video."""
    _run([_tool("ffmpeg"), "-y", "-v", "error", "-i", str(src), "-vn", *mono_args(src),
          "-c:a", "aac", "-b:a", "64k", str(dest)])
    return dest


def load_pcm(src: Path) -> np.ndarray:
    """Decode to 16 kHz mono float32 samples for pitch and volume measurement."""
    proc = subprocess.run(
        [_tool("ffmpeg"), "-v", "error", "-i", str(src), "-vn", "-ac", "1", "-ar", str(SAMPLE_RATE), "-f", "f32le", "-"],
        capture_output=True,
    )
    if proc.returncode != 0:
        raise MediaError("Could not decode the audio for measurement.")
    return np.frombuffer(proc.stdout, dtype=np.float32)
