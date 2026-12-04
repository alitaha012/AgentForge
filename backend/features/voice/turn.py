"""Is the speaker finished? Pipecat Smart Turn v3.2 (Whisper-tiny encoder, ONNX, CPU).

It listens to the audio of the turn so far (last 8 s) and returns the chance that
the sentence is complete. The browser uses it to answer sooner after a finished
sentence and to wait longer after "I want to... um". Download the 8 MB model with
scripts/fetch_turn_model.py; without it everything keeps the fixed silence wait.
"""
from __future__ import annotations

import logging
import os
import threading
from pathlib import Path
from typing import Any, Dict, Optional

_log = logging.getLogger("agentforge.voice")

RATE = 16000
WINDOW_S = 8
FILE = "smart-turn-v3.2-cpu.onnx"
URL = "https://huggingface.co/pipecat-ai/smart-turn-v3/resolve/main/" + FILE

_LOCK = threading.Lock()
_SESSION: Any = None
_FE: Any = None
_BROKEN = False


def model_path() -> Path:
    from ...config import PROJECT_ROOT
    env = os.getenv("AGENTFORGE_SMART_TURN_MODEL", "").strip()
    if env:
        p = Path(env)
        return p if p.is_absolute() else PROJECT_ROOT / p
    return PROJECT_ROOT / "models" / "smart-turn" / FILE


def enabled() -> bool:
    return os.getenv("AGENTFORGE_SMART_TURN", "1").strip() != "0"


def available() -> bool:
    if not enabled() or _BROKEN or not model_path().is_file():
        return False
    import importlib.util
    return importlib.util.find_spec("onnxruntime") is not None


def thresholds() -> Dict[str, float]:
    def f(name: str, default: float) -> float:
        try:
            return float(os.getenv(name, "").strip() or default)
        except ValueError:
            return default
    return {"done": f("AGENTFORGE_SMART_TURN_DONE", 0.8),
            "unsure": f("AGENTFORGE_SMART_TURN_UNSURE", 0.3)}


def _load():
    global _SESSION, _FE
    with _LOCK:
        if _SESSION is None:
            import onnxruntime as ort
            from faster_whisper.feature_extractor import FeatureExtractor
            opts = ort.SessionOptions()
            opts.intra_op_num_threads = 1
            _SESSION = ort.InferenceSession(str(model_path()), sess_options=opts,
                                            providers=["CPUExecutionProvider"])
            _FE = FeatureExtractor(chunk_length=WINDOW_S)
        return _SESSION, _FE


def features(audio, fe):
    """Log-mel of the last 8 s, zero-padded at the front, shape (1, 80, 800)."""
    import numpy as np
    n = RATE * WINDOW_S
    a = np.asarray(audio, dtype=np.float32)[-n:]
    if len(a) < n:
        a = np.pad(a, (n - len(a), 0))
    return fe(a, padding=0, chunk_length=WINDOW_S)[None].astype(np.float32)


def probability(audio) -> Optional[float]:
    """Chance (0..1) that the turn is complete, or None when the model is not usable."""
    global _BROKEN
    if not available() or audio is None or len(audio) < RATE // 4:
        return None
    try:
        import numpy as np
        session, fe = _load()
        feats = features(audio, fe)
        out = session.run(None, {session.get_inputs()[0].name: feats})[0]
        p = float(np.asarray(out).reshape(-1)[0])
        if not 0.0 <= p <= 1.0:
            p = 1.0 / (1.0 + float(np.exp(-p)))
        return p
    except Exception as e:
        _BROKEN = True
        _log.warning("smart turn model failed, using the fixed silence wait: %s", str(e)[:200])
        return None


def verdict(p: Optional[float]) -> Dict[str, Any]:
    if p is None:
        return {}
    t = thresholds()
    return {"p": round(p, 3),
            "state": "done" if p >= t["done"] else "unsure" if p <= t["unsure"] else "maybe"}
