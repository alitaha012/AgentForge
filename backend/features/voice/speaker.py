"""Who is speaking: a voiceprint model, run locally.

A short clip of speech becomes a vector of a few hundred numbers (an
"embedding"). Two clips from the same person give vectors that point the same
way, so the cosine of the angle between them is high; clips from different
people give a lower score. Enrolment averages a few clips of the owner. Later
a spoken turn is scored against that average, and a threshold decides.

This is a convenience filter ("answer only me"), not a lock: a recording of the
owner played through a speaker can pass it, so nothing that needs approval may
rely on it.

The model is NeMo TitaNet-small through sherpa-onnx (CPU, ~40MB, no PyTorch),
fetched once on first use into voices/speaker/, like the speech model.
"""
from __future__ import annotations

import logging
import os
import sys
import threading
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional

_log = logging.getLogger("agentforge.voice.speaker")

MODEL_FILE = "nemo_en_titanet_small.onnx"
MODEL_URL = ("https://github.com/k2-fsa/sherpa-onnx/releases/download/"
             "speaker-recongition-models/" + MODEL_FILE)
MODEL_MIN_BYTES = 20_000_000
RATE = 16000

MIN_ENROL_SECONDS = 1.2      # a clip shorter than this says too little about a voice
MIN_VERIFY_SECONDS = 0.6     # shorter than this is not scored at all
MAX_SECONDS = 20.0
MIN_LEVEL = 0.006            # RMS of 16-bit speech below this is too quiet
CLIP_LEVEL = 0.985           # samples at or above this count as clipped

# Scores from the benchmark in docs/VOICE-ID-PLAN.md (40 synthetic English
# speakers, clean and noisy). One person's microphone can differ, which is why
# the level is a setting and not a constant.
# Set from scripts/voiceid_bench.py (see docs/VOICE-ID-PLAN.md, V9): below 0.60
# other voices start to get through; above 0.70 your own voice is lost in noise.
THRESHOLDS = {"strict": 0.70, "normal": 0.60, "relaxed": 0.50}
UNCERTAIN_BAND = 0.08        # just under the threshold: "not sure it was you"
DEFAULT_LEVEL = "normal"

_LOCK = threading.Lock()
_RUN = threading.Lock()
_EXTRACTOR = None


def available() -> bool:
    import importlib.util
    return (importlib.util.find_spec("sherpa_onnx") is not None
            and importlib.util.find_spec("numpy") is not None)


def _requirements() -> str:
    from ...config import PROJECT_ROOT
    for rel in ("requirements/voice.txt", "requirements-voice.txt"):
        if (PROJECT_ROOT / rel).is_file():
            return rel
    return "requirements/voice.txt"


def how_to_install() -> str:
    return (f'Voice ID needs the sherpa-onnx package. Install it with: '
            f'"{sys.executable}" -m pip install --default-timeout=120 '
            f'--retries 10 -r {_requirements()}  — use that exact python, '
            f'then restart the server. The first use downloads a small model '
            f'(about 40MB) once; after that everything is local.')


def model_dir() -> Path:
    from ...config import PROJECT_ROOT
    env = os.getenv("AGENTFORGE_SPEAKER_MODEL_DIR", "").strip()
    return Path(env) if env else PROJECT_ROOT / "voices" / "speaker"


def model_path() -> Path:
    env = os.getenv("AGENTFORGE_SPEAKER_MODEL", "").strip()
    return Path(env) if env else model_dir() / MODEL_FILE


def model_name() -> str:
    return model_path().name


def model_ready() -> bool:
    p = model_path()
    return p.is_file() and p.stat().st_size >= MODEL_MIN_BYTES


def ensure_model() -> Path:
    """The model file, downloading it once if it is not there yet."""
    p = model_path()
    if model_ready():
        return p
    if os.getenv("AGENTFORGE_SPEAKER_MODEL", "").strip():
        raise FileNotFoundError(f"the speaker model {p} does not exist")
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".part")
    _log.info("downloading the speaker model (about 40MB) to %s", p)
    try:
        req = urllib.request.Request(MODEL_URL, headers={"User-Agent": "agentforge"})
        with urllib.request.urlopen(req, timeout=60) as r, open(tmp, "wb") as f:
            while True:
                chunk = r.read(1 << 20)
                if not chunk:
                    break
                f.write(chunk)
        if tmp.stat().st_size < MODEL_MIN_BYTES:
            raise OSError("the download was cut short")
        tmp.replace(p)
    except Exception as e:
        tmp.unlink(missing_ok=True)
        raise RuntimeError(
            "The voice model could not be downloaded. The first use needs "
            "internet once; or download " + MODEL_URL + " and put it at " +
            str(p) + ". (" + str(e)[:120] + ")") from e
    return p


def _extractor():
    global _EXTRACTOR
    with _LOCK:
        if _EXTRACTOR is None:
            import sherpa_onnx
            path = ensure_model()
            _EXTRACTOR = sherpa_onnx.SpeakerEmbeddingExtractor(
                sherpa_onnx.SpeakerEmbeddingExtractorConfig(
                    model=str(path), num_threads=2))
        return _EXTRACTOR


def warm() -> None:
    if available():
        try:
            _extractor()
        except Exception as e:
            _log.warning("speaker model did not preload: %s", str(e)[:200])


# ---- audio -----------------------------------------------------------------

def load_clip(path: str):
    """Mono 16 kHz floats from a recording (wav, webm, ogg, ...)."""
    from .service import decode
    return decode(path, RATE)


def check_clip(pcm, min_seconds: float = MIN_ENROL_SECONDS) -> Optional[str]:
    """Why this clip cannot be used, in words a person can act on; None if fine."""
    import numpy as np
    n = len(pcm)
    if n < MIN_VERIFY_SECONDS * RATE * 0.5:
        return "That was almost silent. Hold the button, speak, then release."
    secs = n / RATE
    if secs < min_seconds:
        return f"That was too short ({secs:.1f}s). Say the whole phrase."
    rms = float(np.sqrt(np.mean(np.square(pcm)))) if n else 0.0
    if rms < MIN_LEVEL:
        return "That was too quiet. Move closer to the microphone and try again."
    if float(np.mean(np.abs(pcm) >= CLIP_LEVEL)) > 0.01:
        return "That was too loud and distorted. Move back a little and try again."
    return None


def embed(pcm) -> List[float]:
    """A unit-length voiceprint for this speech (clipped to MAX_SECONDS)."""
    import numpy as np
    x = np.asarray(pcm, dtype=np.float32)[: int(MAX_SECONDS * RATE)]
    ex = _extractor()
    with _RUN:
        s = ex.create_stream()
        s.accept_waveform(RATE, x)
        s.input_finished()
        v = np.array(ex.compute(s), dtype=np.float32)
    norm = float(np.linalg.norm(v))
    if not norm or not np.isfinite(norm):
        raise ValueError("no voice could be measured in that clip")
    return (v / norm).tolist()


def centroid(vectors: List[List[float]]) -> List[float]:
    import numpy as np
    m = np.asarray(vectors, dtype=np.float32).mean(axis=0)
    n = float(np.linalg.norm(m))
    return (m / n).tolist() if n else m.tolist()


def score(a: List[float], b: List[float]) -> float:
    import numpy as np
    return float(np.dot(np.asarray(a, np.float32), np.asarray(b, np.float32)))


def threshold(level: str = DEFAULT_LEVEL) -> float:
    env = os.getenv("AGENTFORGE_SPEAKER_THRESHOLD", "").strip()
    if env:
        try:
            return float(env)
        except ValueError:
            pass
    return THRESHOLDS.get(level, THRESHOLDS[DEFAULT_LEVEL])


def decide(value: float, level: str = DEFAULT_LEVEL) -> Dict[str, Any]:
    """match / uncertain / other, with the numbers behind it."""
    t = threshold(level)
    band = "match" if value >= t else ("uncertain" if value >= t - UNCERTAIN_BAND
                                       else "other")
    return {"score": round(value, 3), "threshold": round(t, 3), "band": band,
            "match": band == "match"}


def verify(pcm, vectors: List[List[float]], level: str = DEFAULT_LEVEL) -> Dict[str, Any]:
    """Score one spoken turn against the enrolled voice.

    band: match | uncertain | other, or "short" when the turn is too brief to
    judge (the caller decides what a short turn inherits).
    """
    t = round(threshold(level), 3)
    if len(pcm) / RATE < MIN_VERIFY_SECONDS:
        return {"match": False, "band": "short", "score": 0.0, "threshold": t,
                "reason": "too short to tell"}
    why = check_clip(pcm, MIN_VERIFY_SECONDS)
    if why:
        return {"match": False, "band": "other", "score": 0.0, "threshold": t,
                "reason": why}
    return decide(score(embed(pcm), centroid(vectors)), level)
