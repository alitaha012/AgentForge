"""How a turn was spoken: loudness, pace, pauses and pitch movement.

Camera awareness C6. It looks at the audio of one spoken turn and reports what
the voice did, never what the person feels. Everything is plain numpy and runs
on the clip the voice gate has already accepted.

Measures (per turn):
  level_db     how far the speech sits above the clip's own quiet level, in dB
  pace         syllables per second of speaking time (long pauses left out): intensity peaks that sit
               between dips and are voiced (de Jong and Wempe, 2009). It needs
               no transcript, so it is the same for Arabic and English
  pause_share  the part of the speaking span that is silent pauses
  longest_pause  seconds
  pitch_spread_st  how much the pitch moves, in semitones around its own mean

A turn is compared with the person's own recent turns (a rolling median kept
in memory, numbers only), because what is loud or fast depends on the person
and the microphone. Nothing is written to disk and no audio is kept.
"""
from __future__ import annotations

import threading
from collections import deque
from typing import Any, Deque, Dict, Optional

RATE = 16000
FRAME = 400                  # 25 ms
HOP = 160                    # 10 ms
MIN_PAUSE_S = 0.25           # a silent pause is at least this long
MIN_SPEECH_S = 1.2           # less speech than this is not measured
MIN_DIP_DB = 1.0             # a syllable peak needs a dip of this size beside it
SMOOTH_FRAMES = 3            # intensity smoothing before looking for peaks (10 ms each)
MERGE_S = 0.05               # peaks closer than this are one syllable
VOICED_MIN = 0.45            # normalised autocorrelation needed to call a frame voiced
F0_MIN, F0_MAX = 70.0, 400.0

KEEP = 10                    # turns kept per person for the baseline
MIN_TURNS = 5                # turns needed before anything is compared

_BASE: Dict[str, Deque[Dict[str, float]]] = {}
_LOCK = threading.Lock()


# ---- measuring one clip ----------------------------------------------------

def _frames(pcm):
    import numpy as np
    n = 1 + max(0, (len(pcm) - FRAME) // HOP)
    if len(pcm) < FRAME:
        return np.zeros((0, FRAME), dtype=np.float32)
    idx = np.arange(FRAME)[None, :] + HOP * np.arange(n)[:, None]
    return pcm[idx]


def _smooth(x, k: int):
    import numpy as np
    if k <= 1 or len(x) == 0:
        return x
    pad = np.pad(x, (k // 2, k - 1 - k // 2), mode="edge")
    return np.convolve(pad, np.ones(k) / k, mode="valid")


def _median_filter(m, k: int):
    import numpy as np
    pad = np.pad(m.astype(np.float32), (k // 2, k // 2), mode="edge")
    win = np.lib.stride_tricks.sliding_window_view(pad, k)
    return np.median(win, axis=1) > 0.5


def _periodicity(fr):
    """Per frame: (voiced strength 0..1, pitch in Hz or 0). Autocorrelation by FFT."""
    import numpy as np
    if len(fr) == 0:
        return np.zeros(0), np.zeros(0)
    x = fr - fr.mean(axis=1, keepdims=True)
    x = x * np.hanning(FRAME)[None, :]
    n = 1024
    spec = np.fft.rfft(x, n=n, axis=1)
    ac = np.fft.irfft(spec * np.conj(spec), n=n, axis=1)[:, :FRAME // 2]
    r0 = ac[:, 0] + 1e-12
    lo, hi = int(RATE / F0_MAX), int(RATE / F0_MIN)
    seg = ac[:, lo:hi]
    lag = seg.argmax(axis=1) + lo
    strength = seg.max(axis=1) / r0
    f0 = np.where(strength >= VOICED_MIN, RATE / lag, 0.0)
    return np.clip(strength, 0, 1), f0


def measure(pcm) -> Dict[str, Any]:
    """The numbers for one clip of mono 16 kHz floats."""
    import numpy as np
    pcm = np.asarray(pcm, dtype=np.float32)
    out: Dict[str, Any] = {"seconds": round(len(pcm) / RATE, 2), "enough": False}
    fr = _frames(pcm)
    if len(fr) < 20:
        return out
    rms = np.sqrt(np.mean(np.square(fr), axis=1)) + 1e-9
    db = 20.0 * np.log10(rms)
    floor = float(np.percentile(db, 10))
    top = float(np.percentile(db, 95))
    if top - floor < 8.0:                       # no clear speech above the quiet level
        return out
    thr = floor + max(6.0, 0.35 * (top - floor))
    speech = _median_filter(db > thr, 5)
    idx = np.flatnonzero(speech)
    if len(idx) == 0:
        return out
    first, last = int(idx[0]), int(idx[-1])
    span = (last - first + 1) * HOP / RATE
    speech_s = float(speech.sum()) * HOP / RATE
    out["speech_seconds"] = round(speech_s, 2)
    if speech_s < MIN_SPEECH_S:
        return out

    # pauses: silent runs inside the speaking span
    inside = speech[first:last + 1]
    pauses, run = [], 0
    for s in inside:
        if not s:
            run += 1
        else:
            if run: pauses.append(run)
            run = 0
    min_frames = int(MIN_PAUSE_S * RATE / HOP)
    long_ = [p * HOP / RATE for p in pauses if p >= min_frames]
    pause_total = sum(long_)
    out["pauses"] = len(long_)
    out["longest_pause"] = round(max(long_), 2) if long_ else 0.0
    out["pause_share"] = round(pause_total / span, 3) if span > 0 else 0.0

    # level of the speech above the clip's own quiet level
    out["level_db"] = round(float(db[speech].mean() - floor), 1)

    # syllable nuclei: intensity peaks with a dip beside them, in voiced speech
    strength, f0 = _periodicity(fr)
    sm = _smooth(db, SMOOTH_FRAMES)
    peaks = []
    n = len(sm)
    i = 1
    while i < n - 1:
        if speech[i] and sm[i] >= sm[i - 1] and sm[i] > sm[i + 1]:
            peaks.append(i)
        i += 1
    keep = []
    for k, p in enumerate(peaks):
        left = peaks[k - 1] if k else max(0, p - 30)
        right = peaks[k + 1] if k + 1 < len(peaks) else min(n - 1, p + 30)
        dip_l = sm[p] - float(sm[left:p + 1].min())
        dip_r = sm[p] - float(sm[p:right + 1].min())
        lo, hi = max(0, p - 2), min(n, p + 3)
        if min(dip_l, dip_r) >= MIN_DIP_DB and strength[lo:hi].max() >= VOICED_MIN:
            keep.append(p)
    # peaks closer than 80 ms are one syllable
    merged = []
    for p in keep:
        if merged and (p - merged[-1]) * HOP / RATE < MERGE_S:
            if sm[p] > sm[merged[-1]]:
                merged[-1] = p
        else:
            merged.append(p)
    # articulation rate: syllables per second of speaking, long pauses left out
    articulation_s = max(span - pause_total, 0.1)
    out["syllables"] = len(merged)
    out["pace"] = round(len(merged) / articulation_s, 2)

    # pitch movement, in semitones around the clip's own mean
    v = f0[f0 > 0]
    if len(v) >= 15:
        st = 12.0 * np.log2(v / np.median(v))
        st = np.clip(st, -12, 12)
        out["pitch_spread_st"] = round(float(np.std(st)), 2)
    else:
        out["pitch_spread_st"] = None
    out["enough"] = True
    return out


# ---- comparing with the person's own turns ---------------------------------

_KEYS = ("level_db", "pace", "pause_share", "pitch_spread_st")


def _median(vals):
    s = sorted(vals)
    n = len(s)
    return s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2


def _word(size: float, steps) -> str:
    """none / low / medium / strong from how far a difference is past its steps."""
    a = abs(size)
    return "strong" if a >= steps[2] else "medium" if a >= steps[1] else "low" if a >= steps[0] else "none"


# (low, medium, strong) differences: dB, fraction of usual, share of the span, fraction of usual
_STEPS = {"level_db": (3.0, 6.0, 9.0), "pace": (0.15, 0.30, 0.50),
          "pause_share": (0.08, 0.16, 0.28), "pitch_spread_st": (0.25, 0.50, 0.80)}
_DIRS = {"level_db": ("louder", "quieter"), "pace": ("faster", "slower"),
         "pause_share": ("more pauses", "fewer pauses"), "pitch_spread_st": ("livelier", "flatter")}


def compare(base: Dict[str, float], m: Dict[str, Any]) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    for k in _KEYS:
        if m.get(k) is None or base.get(k) is None:
            out[k] = None
            continue
        if k in ("pace", "pitch_spread_st"):
            diff = (m[k] - base[k]) / max(base[k], 0.05)
        else:
            diff = m[k] - base[k]
        level = _word(diff, _STEPS[k])
        out[k] = {"level": level, "dir": None if level == "none" else _DIRS[k][0 if diff > 0 else 1],
                  "value": m[k], "usual": round(base[k], 2)}
    return out


def turn(user_id: str, pcm) -> Dict[str, Any]:
    """Measure a turn, compare it with this person's recent turns, then add it to them.
    Returns {"enough": False} when there was too little speech to say anything."""
    m = measure(pcm)
    if not m.get("enough"):
        return {"enough": False, "seconds": m.get("seconds", 0.0), "speech_seconds": m.get("speech_seconds", 0.0)}
    with _LOCK:
        rows = list(_BASE.get(user_id, ()))
    out: Dict[str, Any] = {"enough": True, "seconds": m["seconds"], "speech_seconds": m["speech_seconds"],
                           "pauses": m["pauses"], "longest_pause": m["longest_pause"],
                           "syllables": m["syllables"], "turns_known": len(rows)}
    if len(rows) >= MIN_TURNS:
        base = {}
        for k in _KEYS:
            vals = [r[k] for r in rows if r.get(k) is not None]
            base[k] = _median(vals) if len(vals) >= MIN_TURNS else None
        out["compared"] = True
        out["cues"] = compare(base, m)
    else:
        out["compared"] = False
        out["cues"] = {k: None for k in _KEYS}
    with _LOCK:
        _BASE.setdefault(user_id, deque(maxlen=KEEP)).append({k: m.get(k) for k in _KEYS})
    return out


def forget(user_id: str) -> None:
    with _LOCK:
        _BASE.pop(user_id, None)


def turns_known(user_id: str) -> int:
    with _LOCK:
        return len(_BASE.get(user_id, ()))


def analyse_path(user_id: str, path: str) -> Optional[Dict[str, Any]]:
    """Decode a recording and run turn(). None if it cannot be read."""
    try:
        from .service import decode
        return turn(user_id, decode(path, RATE))
    except Exception:
        return None
