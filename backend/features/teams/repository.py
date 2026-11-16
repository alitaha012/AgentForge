"""Teams, as rows."""
from __future__ import annotations

import json
import time
from typing import Any, Dict, List, Optional

from ...core.db import DB, LOCK, nid


def save_team(sid: str, spec: Dict[str, Any], runtime: str, runtime_ref: str,
              user_id: str) -> str:
    tid = nid()
    DB.execute(
        "INSERT INTO teams (id,session_id,name,spec,runtime,runtime_ref,created,user_id)"
        " VALUES (?,?,?,?,?,?,?,?)",
        (tid, sid, spec.get("team_name", "team"),
         json.dumps(spec, ensure_ascii=False), runtime, runtime_ref, time.time(),
         user_id))
    DB.commit()
    return tid


def update_team_spec(tid: str, spec: Dict[str, Any]) -> None:
    DB.execute("UPDATE teams SET spec=? WHERE id=?",
               (json.dumps(spec, ensure_ascii=False), tid))
    DB.commit()


def get_team(tid: str, user_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """With user_id given, a team belonging to anyone else is simply not found."""
    if user_id is None:
        row = DB.execute("SELECT * FROM teams WHERE id=?", (tid,)).fetchone()
    else:
        row = DB.execute("SELECT * FROM teams WHERE id=? AND user_id=?",
                         (tid, user_id)).fetchone()
    if not row:
        return None
    d = dict(row)
    d["spec"] = json.loads(d["spec"])
    return d


def delete_team(tid: str, user_id: Optional[str] = None) -> Optional[Dict[str, int]]:
    """Delete a team and everything that belongs only to it.

    Runs, their traces and their checkpointed steps go with it. Keeping them
    would leave rows pointing at a team that no longer exists: the admin view
    joins runs to teams, so orphans would be counted but not attributable,
    and nobody could open them. The caller is told how much went, because
    deleting a team quietly also deleting its history would be a surprise.

    Returns None when the team is not this user's, so a caller can answer 404
    without revealing that someone else's team has that id.
    """
    if get_team(tid, user_id) is None:
        return None
    with LOCK:
        runs = [r["id"] for r in
                DB.execute("SELECT id FROM runs WHERE team_id=?", (tid,))]
        traces = steps = 0
        for rid in runs:
            traces += DB.execute("DELETE FROM trace WHERE run_id=?",
                                 (rid,)).rowcount or 0
            steps += DB.execute("DELETE FROM run_steps WHERE run_id=?",
                                (rid,)).rowcount or 0
        DB.execute("DELETE FROM runs WHERE team_id=?", (tid,))
        DB.execute("DELETE FROM teams WHERE id=?", (tid,))
        DB.commit()
    return {"runs": len(runs), "trace_rows": traces, "steps": steps}


def list_teams(user_id: Optional[str] = None) -> List[Dict[str, Any]]:
    if user_id is None:
        rows = DB.execute(
            "SELECT id,name,runtime,created FROM teams ORDER BY created DESC"
        ).fetchall()
    else:
        rows = DB.execute(
            "SELECT id,name,runtime,created FROM teams WHERE user_id=?"
            " ORDER BY created DESC", (user_id,)).fetchall()
    return [dict(r) for r in rows]
