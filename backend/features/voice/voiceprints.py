"""Stored voiceprints, one per user.

Only the numbers are kept (a few hundred per enrolment clip), never the
recordings. A person can read their own state and delete it; nobody else's
voiceprint is reachable through any function here, because every one takes the
user id and filters on it.
"""
from __future__ import annotations

import struct
import time
from typing import Any, Dict, List, Optional

from ...core.db import DB, LOCK

MAX_SAMPLES = 20
MIN_SAMPLES = 6       # enough to count as enrolled
TARGET_SAMPLES = 10   # what the enrolment screen asks for


def _pack(vectors: List[List[float]]) -> bytes:
    flat = [x for v in vectors for x in v]
    return struct.pack(f"<{len(flat)}f", *flat)


def _unpack(blob: bytes, dim: int) -> List[List[float]]:
    if not blob or not dim:
        return []
    n = len(blob) // 4
    flat = struct.unpack(f"<{n}f", blob)
    return [list(flat[i:i + dim]) for i in range(0, n - n % dim, dim)]


def get(user_id: str) -> Optional[Dict[str, Any]]:
    r = DB.execute("SELECT * FROM voiceprints WHERE user_id=?",
                   (user_id,)).fetchone()
    if not r:
        return None
    d = dict(r)
    d["vectors"] = _unpack(d.get("vectors") or b"", d.get("dim") or 0)
    return d


def add_sample(user_id: str, model: str, vector: List[float]) -> int:
    """Add one enrolment clip's vector; returns how many samples there are now.

    A voiceprint made with a different model cannot be mixed with this one, so
    it starts over.
    """
    cur = get(user_id)
    keep = []
    level = "normal"
    created = time.time()
    if cur and cur["model"] == model and cur["dim"] == len(vector):
        keep = cur["vectors"]
        level = cur.get("strictness") or "normal"
        created = cur.get("created") or created
    vectors = (keep + [vector])[-MAX_SAMPLES:]
    with LOCK:
        DB.execute(
            "INSERT INTO voiceprints (user_id,model,dim,samples,vectors,"
            "strictness,created,updated) VALUES (?,?,?,?,?,?,?,?) "
            "ON CONFLICT(user_id) DO UPDATE SET model=excluded.model, "
            "dim=excluded.dim, samples=excluded.samples, "
            "vectors=excluded.vectors, updated=excluded.updated",
            (user_id, model, len(vector), len(vectors), _pack(vectors), level,
             created, time.time()))
        DB.commit()
    return len(vectors)


def set_strictness(user_id: str, level: str) -> bool:
    with LOCK:
        cur = DB.execute("UPDATE voiceprints SET strictness=?, updated=? "
                         "WHERE user_id=?", (level, time.time(), user_id))
        DB.commit()
        return cur.rowcount == 1


def delete(user_id: str) -> bool:
    with LOCK:
        cur = DB.execute("DELETE FROM voiceprints WHERE user_id=?", (user_id,))
        DB.commit()
        return cur.rowcount == 1


def enrolled(row: Optional[Dict[str, Any]]) -> bool:
    return bool(row and (row.get("samples") or 0) >= MIN_SAMPLES)


def view(row: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """What the API may show: counts and settings, never the vectors."""
    if not row:
        return {"enrolled": False, "samples": 0, "strictness": "normal",
                "needed": MIN_SAMPLES, "target": TARGET_SAMPLES}
    return {"enrolled": enrolled(row), "samples": row["samples"],
            "strictness": row.get("strictness") or "normal",
            "needed": MIN_SAMPLES, "target": TARGET_SAMPLES,
            "model": row.get("model") or "", "updated": row.get("updated") or 0}
