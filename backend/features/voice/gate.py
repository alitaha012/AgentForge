"""Owner-only gate for spoken turns.

POST /api/voice can be asked to check who is speaking (verify=1). The clip is
scored against the signed-in user's voiceprint before any words are read, so
another person's speech never becomes text. With no voiceprint, or no speaker
engine, the gate is open and the answer says so (band "off").
"""
from __future__ import annotations

import threading
import time
from collections import deque
from typing import Any, Deque, Dict, List

from . import prosody, service, speaker, voiceprints

_RECENT: Dict[str, Deque[Dict[str, Any]]] = {}
_LOCK = threading.Lock()
KEEP = 10


def _remember(user_id: str, result: Dict[str, Any]) -> None:
    entry = {"at": int(time.time()), "band": result.get("band", ""),
             "score": round(float(result.get("score") or 0.0), 2),
             "threshold": result.get("threshold") or 0.0}
    with _LOCK:
        _RECENT.setdefault(user_id, deque(maxlen=KEEP)).appendleft(entry)


def recent(user_id: str) -> List[Dict[str, Any]]:
    """The last few checks, newest first: when, the verdict and the score.
    Kept in memory only, per user, so it can be used to tune strictness."""
    with _LOCK:
        return list(_RECENT.get(user_id, ()))


def forget(user_id: str) -> None:
    with _LOCK:
        _RECENT.pop(user_id, None)
    prosody.forget(user_id)

OFF = {"band": "off", "match": True, "score": 0.0, "threshold": 0.0}

# A turn is read when it is the owner, or too short to judge. The client
# decides what a short turn inherits (see voicegate.js).
READ_BANDS = {"off", "match", "short"}


def check(user_id: str, path: str) -> Dict[str, Any]:
    row = voiceprints.get(user_id)
    if not voiceprints.enrolled(row) or not speaker.available():
        return dict(OFF)
    try:
        pcm = service.decode(path)
        out = speaker.verify(pcm, row["vectors"], row.get("strictness") or "normal")
    except Exception:
        # Could not judge: fail closed, because the user asked for owner-only.
        out = {"band": "other", "match": False, "score": 0.0, "threshold": 0.0,
               "reason": "could not check the voice"}
    result = {k: out[k] for k in ("band", "match", "score", "threshold") if k in out}
    _remember(user_id, result)
    return result


def readable(result: Dict[str, Any]) -> bool:
    return result.get("band") in READ_BANDS
