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


STATUSES = ("pending", "approved", "rejected")
# Feedback the supervisor may see: approved, or from before reviews existed.
_USABLE = "COALESCE(status,'approved')='approved'"


def save(run_id: str, team_id: str, user_id: str, rating: int,
         comment: str = "", status: str = "approved") -> None:
    rating = 1 if rating > 0 else -1
    status = status if status in STATUSES else "approved"
    with LOCK:
        DB.execute(
            "INSERT INTO run_feedback(run_id,team_id,user_id,rating,comment,created,status)"
            " VALUES(?,?,?,?,?,?,?) ON CONFLICT(run_id) DO UPDATE SET"
            " rating=excluded.rating, comment=excluded.comment,"
            " user_id=excluded.user_id, created=excluded.created,"
            " status=excluded.status, reviewed=NULL",
            (run_id, team_id, user_id, rating, (comment or "").strip()[:1000],
             time.time(), status))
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
        f" AND {_USABLE} ORDER BY rating ASC, created DESC LIMIT ?", (team_id, limit)).fetchall()
    if not rows:
        return ""
    lines = [f"- {'Liked' if r['rating'] > 0 else 'Not good'}: {r['comment']}"
             for r in rows]
    return ("Feedback people gave on earlier runs of this team. Apply it, "
            "and do not repeat what they disliked:\n" + "\n".join(lines))


def lessons(team_id: str, limit: int = 50) -> List[Dict[str, Any]]:
    """Every piece of feedback that has words with it, pending ones first."""
    rows = DB.execute(
        "SELECT run_id,rating,comment,created,user_id,"
        " COALESCE(status,'approved') AS status, reviewed FROM run_feedback"
        " WHERE team_id=? AND comment!='' ORDER BY"
        " CASE COALESCE(status,'approved') WHEN 'pending' THEN 0 ELSE 1 END,"
        " created DESC LIMIT ?", (team_id, limit)).fetchall()
    return [dict(r) for r in rows]


def pending_count(team_id: str) -> int:
    return DB.execute("SELECT COUNT(*) FROM run_feedback WHERE team_id=? AND comment!=''"
                      " AND status='pending'", (team_id,)).fetchone()[0]


def decide(team_id: str, run_id: str, status: str,
           comment: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """The owner's decision on one lesson. Editing the words is allowed, so a
    rambling or one-off complaint can be turned into something general."""
    if status not in STATUSES:
        return None
    row = DB.execute("SELECT run_id FROM run_feedback WHERE run_id=? AND team_id=?"
                     " AND comment!=''", (run_id, team_id)).fetchone()
    if not row:
        return None
    with LOCK:
        if comment is not None and comment.strip():
            DB.execute("UPDATE run_feedback SET comment=? WHERE run_id=?",
                       (comment.strip()[:1000], run_id))
        DB.execute("UPDATE run_feedback SET status=?, reviewed=? WHERE run_id=?",
                   (status, time.time(), run_id))
        DB.commit()
    return next((x for x in lessons(team_id) if x["run_id"] == run_id), None)
