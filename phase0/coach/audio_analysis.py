"""Deterministic vocal measurements from raw audio (requirements §5.4, §7).

Pitch is estimated per 40 ms frame by normalized autocorrelation, which is
reliable enough to measure *variation* in a speaking voice. Volume is RMS level
in dB. Both are measured only on voiced frames, so pauses don't count as
"monotone" or "quiet".
"""

from __future__ import annotations

import numpy as np

from .media import SAMPLE_RATE

FRAME = 640          # 40 ms at 16 kHz
HOP = 320            # 20 ms
MIN_HZ, MAX_HZ = 70.0, 400.0
VOICING_THRESHOLD = 0.45
MONOTONE_WINDOW_S = 8.0
MONOTONE_SEMITONES = 1.5


def _frames(samples: np.ndarray) -> np.ndarray:
    if len(samples) < FRAME:
        return np.zeros((0, FRAME), dtype=np.float32)
    count = 1 + (len(samples) - FRAME) // HOP
    idx = np.arange(FRAME)[None, :] + HOP * np.arange(count)[:, None]
    return samples[idx]


def analyse(samples: np.ndarray) -> dict:
    """Returns per-frame pitch and level tracks plus summary statistics.

    Times are seconds from the start of the recording.
    """
    frames = _frames(samples.astype(np.float32))
    n = len(frames)
    times = (np.arange(n) * HOP + FRAME / 2) / SAMPLE_RATE
    if n == 0:
        return {"times": [], "pitch_hz": [], "level_db": [], "voiced": []}

    rms = np.sqrt(np.mean(frames**2, axis=1) + 1e-12)
    level_db = 20 * np.log10(rms + 1e-9)
    # Frames well below the loud parts of the recording are treated as silence.
    loud_ref = np.percentile(level_db, 95)
    has_energy = level_db > loud_ref - 30

    min_lag = int(SAMPLE_RATE / MAX_HZ)
    max_lag = int(SAMPLE_RATE / MIN_HZ)
    pitch = np.zeros(n)
    voiced = np.zeros(n, dtype=bool)
    window = np.hanning(FRAME).astype(np.float32)
    nfft = 2048
    for start in range(0, n, 2000):
        chunk = frames[start:start + 2000] * window
        chunk = chunk - chunk.mean(axis=1, keepdims=True)
        spec = np.fft.rfft(chunk, nfft, axis=1)
        ac = np.fft.irfft(np.abs(spec) ** 2, nfft, axis=1)[:, : max_lag + 1]
        ac = ac / (ac[:, :1] + 1e-12)
        region = ac[:, min_lag : max_lag + 1]
        best = np.argmax(region, axis=1)
        strength = region[np.arange(len(region)), best]
        lag = best + min_lag
        pitch[start:start + len(chunk)] = SAMPLE_RATE / lag
        voiced[start:start + len(chunk)] = strength > VOICING_THRESHOLD

    voiced &= has_energy
    return {
        "times": times.tolist(),
        "pitch_hz": pitch.tolist(),
        "level_db": level_db.tolist(),
        "voiced": voiced.tolist(),
    }


def _semitones(hz: np.ndarray) -> np.ndarray:
    return 12 * np.log2(hz / 100.0)


def summarise(track: dict, start_s: float, end_s: float) -> dict:
    """Pitch and volume variation within the speech (t = 0 to the last word)."""
    times = np.asarray(track["times"])
    if len(times) == 0:
        return {"pitch_variation_semitones": None, "volume_variation_db": None,
                "median_pitch_hz": None, "monotone_stretches": [], "pitch_curve": [], "volume_curve": []}
    pitch = np.asarray(track["pitch_hz"])
    level = np.asarray(track["level_db"])
    voiced = np.asarray(track["voiced"]) & (times >= start_s) & (times <= end_s)
    if voiced.sum() < 50:
        return {"pitch_variation_semitones": None, "volume_variation_db": None,
                "median_pitch_hz": None, "monotone_stretches": [], "pitch_curve": [], "volume_curve": []}

    st = _semitones(pitch[voiced])
    # Remove octave errors and other outliers before measuring spread.
    lo, hi = np.percentile(st, [5, 95])
    core = st[(st >= lo) & (st <= hi)]
    pitch_var = float(np.std(core))
    lv = level[voiced]
    lo, hi = np.percentile(lv, [5, 95])
    vol_var = float(np.std(lv[(lv >= lo) & (lv <= hi)]))

    # Monotone stretches: windows where voiced pitch barely moves.
    stretches: list[list[float]] = []
    t = start_s
    while t + MONOTONE_WINDOW_S <= end_s:
        sel = voiced & (times >= t) & (times < t + MONOTONE_WINDOW_S)
        if sel.sum() >= 100:  # at least 2 s of voiced speech in the window
            w = _semitones(pitch[sel])
            a, b = np.percentile(w, [10, 90])
            if np.std(w[(w >= a) & (w <= b)]) < MONOTONE_SEMITONES:
                if stretches and t <= stretches[-1][1]:
                    stretches[-1][1] = t + MONOTONE_WINDOW_S
                else:
                    stretches.append([t, t + MONOTONE_WINDOW_S])
        t += MONOTONE_WINDOW_S / 2

    # 5-second curves for charts.
    pitch_curve, volume_curve = [], []
    t = start_s
    while t < end_s:
        sel = voiced & (times >= t) & (times < t + 5)
        if sel.sum() >= 10:
            pitch_curve.append({"t": round(t - start_s, 1), "semitone_spread": round(float(np.std(_semitones(pitch[sel]))), 2)})
            volume_curve.append({"t": round(t - start_s, 1), "level_db": round(float(np.mean(level[sel])), 1)})
        t += 5

    return {
        "pitch_variation_semitones": round(pitch_var, 2),
        "volume_variation_db": round(vol_var, 2),
        "median_pitch_hz": round(float(np.median(pitch[voiced])), 1),
        # Times below are seconds from t = 0 (the first spoken word).
        "monotone_stretches": [{"start": round(a - start_s, 1), "end": round(b - start_s, 1)} for a, b in stretches],
        "pitch_curve": pitch_curve,
        "volume_curve": volume_curve,
    }
