from __future__ import annotations

import time
from typing import Any, Dict, List

from ..config import (LOGIN_BASE_LOCK_S, LOGIN_FREE_TRIES, LOGIN_MAX_LOCK_S,
                      LOGIN_WINDOW_S)
from ..core.db import DB, LOCK


def locked_for(bucket: str) -> float:
    row = DB.execute("SELECT locked_until FROM login_fails WHERE bucket=?",
                     (bucket,)).fetchone()
    if not row or not row["locked_until"]:
        return 0.0
    return max(0.0, float(row["locked_until"]) - time.time())


def note_failure(bucket: str, kind: str) -> float:
    now = time.time()
    with LOCK:
        row = DB.execute("SELECT * FROM login_fails WHERE bucket=?",
                         (bucket,)).fetchone()
        if row and now - float(row["last_at"] or 0) > LOGIN_WINDOW_S:
            row = None
        fails = (row["fails"] if row else 0) + 1
        over = max(0, fails - LOGIN_FREE_TRIES)
        lock = 0.0
        if over:
            lock = min(LOGIN_BASE_LOCK_S * (2 ** (over - 1)), LOGIN_MAX_LOCK_S)
        DB.execute(
            "INSERT OR REPLACE INTO login_fails "
            "(bucket,kind,fails,first_at,last_at,locked_until) "
            "VALUES (?,?,?,?,?,?)",
            (bucket, kind, fails,
             (row["first_at"] if row else now), now, now + lock))
        DB.commit()
    return lock


def clear(*buckets: str) -> None:
    with LOCK:
        for b in buckets:
            DB.execute("DELETE FROM login_fails WHERE bucket=?", (b,))
        DB.commit()


def lockouts() -> List[Dict[str, Any]]:
    now = time.time()
    rows = DB.execute(
        "SELECT * FROM login_fails WHERE locked_until > ? ORDER BY last_at DESC",
        (now,)).fetchall()
    return [{"bucket": r["bucket"], "kind": r["kind"], "fails": r["fails"],
             "seconds_left": int(float(r["locked_until"]) - now)} for r in rows]
