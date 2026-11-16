"""Slowing down password guessing.

Two independent buckets are counted: one on the account name, one on the
caller's address. The account bucket stops one password being guessed from
many machines; the address bucket stops one machine working through many
accounts. Either tripping is enough to make the caller wait.

The counters live on disk rather than in memory, so a restart is not a way
to clear a lockout, and so the admin can see that one happened at all.
"""
from __future__ import annotations

import time
from typing import Any, Dict, List

from ..config import (LOGIN_BASE_LOCK_S, LOGIN_FREE_TRIES, LOGIN_MAX_LOCK_S,
                      LOGIN_WINDOW_S)
from ..core.db import DB, LOCK


def locked_for(bucket: str) -> float:
    """Seconds still to wait on this bucket, or 0."""
    row = DB.execute("SELECT locked_until FROM login_fails WHERE bucket=?",
                     (bucket,)).fetchone()
    if not row or not row["locked_until"]:
        return 0.0
    return max(0.0, float(row["locked_until"]) - time.time())


def note_failure(bucket: str, kind: str) -> float:
    """Record one failure. Returns the lock it earned, in seconds.

    Five tries before the first pause, then the wait doubles: 1, 2, 4, 8
    minutes, capped. Slow enough to make guessing pointless, forgiving
    enough that a person who mistypes twice notices nothing.
    """
    now = time.time()
    with LOCK:
        row = DB.execute("SELECT * FROM login_fails WHERE bucket=?",
                         (bucket,)).fetchone()
        # A long-quiet bucket starts over: yesterday's typo should not count
        # toward today's lockout.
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
    """A correct password forgives everything that came before it."""
    with LOCK:
        for b in buckets:
            DB.execute("DELETE FROM login_fails WHERE bucket=?", (b,))
        DB.commit()


def lockouts() -> List[Dict[str, Any]]:
    """Buckets currently locked, for the admin view."""
    now = time.time()
    rows = DB.execute(
        "SELECT * FROM login_fails WHERE locked_until > ? ORDER BY last_at DESC",
        (now,)).fetchall()
    return [{"bucket": r["bucket"], "kind": r["kind"], "fails": r["fails"],
             "seconds_left": int(float(r["locked_until"]) - now)} for r in rows]
