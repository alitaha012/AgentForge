"""Counts and timings of voice requests since the server started (last 200 turns)."""
from __future__ import annotations

import threading
import time
from collections import deque
from typing import Any, Deque, Dict

_LOCK = threading.Lock()
_TURNS: Deque[Dict[str, Any]] = deque(maxlen=200)
_STARTED = time.time()
_ERRORS = 0


def record(*, words_ms: int = 0, check_ms: int = 0, seconds: float = 0.0,
           device: str = "", model: str = "", heard: bool = False) -> None:
    with _LOCK:
        _TURNS.append({"at": time.time(), "words_ms": int(words_ms),
                       "check_ms": int(check_ms), "seconds": float(seconds),
                       "device": device, "model": model, "heard": bool(heard)})


def record_error(reason: str = "") -> None:
    global _ERRORS
    with _LOCK:
        _ERRORS += 1
        _TURNS.append({"at": time.time(), "error": reason[:120]})


def _pct(values, p: float) -> int:
    if not values:
        return 0
    v = sorted(values)
    return int(v[min(len(v) - 1, int(round(p * (len(v) - 1))))])


def summary() -> Dict[str, Any]:
    with _LOCK:
        turns = list(_TURNS)
        errors = _ERRORS
    ok = [t for t in turns if "error" not in t]
    words = [t["words_ms"] for t in ok]
    return {
        "uptime_s": int(time.time() - _STARTED),
        "turns": len(ok),
        "errors": errors,
        "heard": sum(1 for t in ok if t["heard"]),
        "nothing_heard": sum(1 for t in ok if not t["heard"]),
        "words_ms": {"p50": _pct(words, 0.5), "p95": _pct(words, 0.95),
                     "max": max(words) if words else 0},
        "device": ok[-1]["device"] if ok else "",
        "model": ok[-1]["model"] if ok else "",
        "recent_errors": [t["error"] for t in turns if "error" in t][-5:],
    }
