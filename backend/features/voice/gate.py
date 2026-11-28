"""Owner-only gate for spoken turns.

POST /api/voice can be asked to check who is speaking (verify=1). The clip is
scored against the signed-in user's voiceprint before any words are read, so
another person's speech never becomes text. With no voiceprint, or no speaker
engine, the gate is open and the answer says so (band "off").
"""
from __future__ import annotations

from typing import Any, Dict

from . import service, speaker, voiceprints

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
        return {"band": "other", "match": False, "score": 0.0, "threshold": 0.0,
                "reason": "could not check the voice"}
    return {k: out[k] for k in ("band", "match", "score", "threshold") if k in out}


def readable(result: Dict[str, Any]) -> bool:
    return result.get("band") in READ_BANDS
