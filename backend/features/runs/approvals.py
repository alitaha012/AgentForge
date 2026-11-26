"""Human approval gate: pause a run before a sensitive agent acts.

The owner marks agents as "needs approval". When a run is about to hand work
to one of them, the run writes a pending request here, announces it on the
stream, and waits. The owner can approve it as it stands, approve it with an
edited instruction, or reject it with a note the supervisor will see; if
nobody answers in time the request expires and counts as a rejection, so an
unattended scheduled or webhook run never does something nobody agreed to.

The gate sits at the agent step, not at individual tool calls, because tools
run inside the Hermes CLI where we cannot intercept them. It works the same
for every runtime. Decisions live in the database, so approving from another
tab or device reaches the waiting run.
"""
from __future__ import annotations

import time
from typing import Any, Dict, List, Optional

from ...config import int_env
from ...core.db import DB, LOCK, nid
from ..teams import access
from ..teams import repository as teams_repo
from . import repository as runs_repo

POLL_S = 0.5
MAX_NOTE = 1000
MAX_INSTRUCTION = 8000


def timeout_s() -> int:
    """How long a request waits for a human. Seconds; default 15 minutes."""
    return max(1, int_env("AGENTFORGE_APPROVAL_TIMEOUT_S", 900))


def needs_approval(run_id: str, agent: str) -> bool:
    run = runs_repo.get_run(run_id) if run_id else None
    if not run:
        return False
    team = teams_repo.get_team(run["team_id"])
    return agent in teams_repo.approval_agents(team)


def request(run_id: str, agent: str, instruction: str) -> str:
    aid = nid()
    with LOCK:
        DB.execute("INSERT INTO approvals (id,run_id,agent,instruction,status,"
                   "note,edited,created,decided) VALUES (?,?,?,?,?,?,?,?,?)",
                   (aid, run_id, agent, instruction[:MAX_INSTRUCTION],
                    "pending", "", "", time.time(), None))
        DB.commit()
    return aid


def get(aid: str) -> Optional[Dict[str, Any]]:
    row = DB.execute("SELECT * FROM approvals WHERE id=?", (aid,)).fetchone()
    return dict(row) if row else None


def _close(aid: str, status: str, note: str, edited: str = "") -> bool:
    """Move a request out of 'pending' exactly once."""
    with LOCK:
        cur = DB.execute("UPDATE approvals SET status=?, note=?, edited=?, "
                         "decided=? WHERE id=? AND status='pending'",
                         (status, note[:MAX_NOTE], edited[:MAX_INSTRUCTION],
                          time.time(), aid))
        DB.commit()
        return cur.rowcount == 1


def decide(aid: str, user_id: str, approve: bool, note: str = "",
           instruction: str = "") -> Optional[bool]:
    """Record the owner's decision. None = no such request for this user,
    False = it was already decided or expired, True = recorded."""
    row = get(aid)
    if not row or not access.allows(access.run_role(row["run_id"], user_id),
                                    "operator"):
        return None
    edited = ""
    instruction = (instruction or "").strip()
    if approve and instruction and instruction != row["instruction"]:
        edited = instruction
    return _close(aid, "approved" if approve else "rejected",
                  (note or "").strip(), edited)


def expire(aid: str, note: str = "no one answered in time") -> Dict[str, Any]:
    _close(aid, "expired", note)
    return get(aid)


def wait(aid: str, run_id: str, timeout: Optional[float] = None,
         expire_on_timeout: bool = True) -> Dict[str, Any]:
    """Block until the request is decided, the run is cancelled, or time
    runs out. Returns the row; anything but 'approved' means the agent must
    not run. With expire_on_timeout=False a timeout just returns the row
    still pending, so a caller can wait in slices."""
    deadline = time.monotonic() + (timeout if timeout is not None else timeout_s())
    while True:
        row = get(aid) or {"status": "expired", "note": "request vanished"}
        if row["status"] != "pending":
            return row
        if runs_repo.is_cancel_requested(run_id):
            _close(aid, "expired", "the run was cancelled")
            return get(aid)
        if time.monotonic() >= deadline:
            return expire(aid) if expire_on_timeout else row
        time.sleep(POLL_S)


def for_run(run_id: str) -> List[Dict[str, Any]]:
    rows = DB.execute("SELECT * FROM approvals WHERE run_id=? ORDER BY created",
                      (run_id,)).fetchall()
    return [dict(r) for r in rows]


def pending_for_user(user_id: str) -> List[Dict[str, Any]]:
    """Open requests across the owner's runs, for a page reload mid-pause."""
    rows = DB.execute(
        "SELECT a.* FROM approvals a JOIN runs r ON r.id=a.run_id "
        "JOIN teams t ON t.id=r.team_id "
        "WHERE a.status='pending' AND (t.user_id=? OR t.id IN ("
        "SELECT team_id FROM team_members WHERE user_id=? AND role='operator'))"
        " ORDER BY a.created", (user_id, user_id)).fetchall()
    return [dict(r) for r in rows]
