"""What people said about earlier runs, fed back into the next one.

After a run the person can rate it (+1 good, -1 not good) and say why.
The latest comments for the team, bad ratings first, are added to the
supervisor's instructions so the same mistake is not repeated: the team
learns from being told, without anyone editing a prompt.
"""
from __future__ import annotations

import time
from typing import Any, Dict, List, Optional

from ...core.db import DB, LOCK


def save(run_id: str, team_id: str, user_id: str, rating: int,
         comment: str = "") -> None:
    rating = 1 if rating > 0 else -1
    with LOCK:
        DB.execute(
            "INSERT INTO run_feedback(run_id,team_id,user_id,rating,comment,created)"
            " VALUES(?,?,?,?,?,?) ON CONFLICT(run_id) DO UPDATE SET"
            " rating=excluded.rating, comment=excluded.comment,"
            " user_id=excluded.user_id, created=excluded.created",
            (run_id, team_id, user_id, rating, (comment or "").strip()[:1000],
             time.time()))
        DB.commit()


def get(run_id: str) -> Optional[Dict[str, Any]]:
    r = DB.execute("SELECT * FROM run_feedback WHERE run_id=?", (run_id,)).fetchone()
    return dict(r) if r else None


def summary(team_id: str, limit: int = 10) -> Dict[str, Any]:
    up = DB.execute("SELECT COUNT(*) FROM run_feedback WHERE team_id=? AND rating>0",
                   (team_id,)).fetchone()[0]
    down = DB.execute("SELECT COUNT(*) FROM run_feedback WHERE team_id=? AND rating<0",
                     (team_id,)).fetchone()[0]
    rows = DB.execute(
        "SELECT run_id,rating,comment,created FROM run_feedback WHERE team_id=?"
        " ORDER BY created DESC LIMIT ?", (team_id, limit)).fetchall()
    return {"up": up, "down": down, "recent": [dict(r) for r in rows]}


def prompt(team_id: str, limit: int = 4) -> str:
    """A short block for the supervisor, or '' when nobody has said anything."""
    if not team_id:
        return ""
    rows = DB.execute(
        "SELECT rating,comment FROM run_feedback WHERE team_id=? AND comment!=''"
        " ORDER BY rating ASC, created DESC LIMIT ?", (team_id, limit)).fetchall()
    if not rows:
        return ""
    lines = [f"- {'Liked' if r['rating'] > 0 else 'Not good'}: {r['comment']}"
             for r in rows]
    return ("Feedback people gave on earlier runs of this team. Apply it, "
            "and do not repeat what they disliked:\n" + "\n".join(lines))
