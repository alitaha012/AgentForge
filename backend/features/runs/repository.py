"""Runs, their event trace, and the checkpoints a resume is built from."""
from __future__ import annotations

import hashlib
import time
from typing import Any, Dict, List, Optional

from ...core.db import DB, LOCK, nid


# ---------------------------------------------------------------- runs
def start_run(team_id: str, message: str, user_id: str = "") -> str:
    rid = nid()
    DB.execute("INSERT INTO runs (id,team_id,message,answer,created,finished,"
               "user_id,status,agent_calls) VALUES (?,?,?,?,?,?,?,?,?)",
               (rid, team_id, message, None, time.time(), None, user_id,
                "running", 0))
    DB.commit()
    return rid


def finish_run(run_id: str, answer: str, status: str = "") -> None:
    if not status:
        status = "done" if answer else "failed"
    DB.execute("UPDATE runs SET answer=?, finished=?, status=? WHERE id=?",
               (answer, time.time(), status, run_id))
    DB.commit()


def bump_run_agents(run_id: str) -> None:
    with LOCK:
        DB.execute(
            "UPDATE runs SET agent_calls = COALESCE(agent_calls,0)+1 WHERE id=?",
            (run_id,))
        DB.commit()


def get_run(run_id: str, user_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """One run. With user_id, another person's run is simply not found."""
    sql = "SELECT * FROM runs WHERE id=?"
    args: tuple = (run_id,)
    if user_id is not None:
        sql += " AND user_id=?"
        args += (user_id,)
    row = DB.execute(sql, args).fetchone()
    return dict(row) if row else None


def run_owner(run_id: str) -> Optional[str]:
    row = DB.execute(
        "SELECT t.user_id u FROM runs r JOIN teams t ON t.id = r.team_id"
        " WHERE r.id = ?", (run_id,)).fetchone()
    return row["u"] if row else None


# ---------------------------------------------------------------- checkpoints
def step_key(agent: str, instruction: str) -> str:
    """Identity of a unit of work: who was asked, and what for."""
    return hashlib.sha256(
        f"{agent}\x00{(instruction or '').strip()}".encode("utf-8")
    ).hexdigest()[:16]


def save_step(run_id: str, agent: str, instruction: str, result: str) -> None:
    with LOCK:
        DB.execute(
            "INSERT OR REPLACE INTO run_steps "
            "(run_id,step_key,agent,instruction,result,created) "
            "VALUES (?,?,?,?,?,?)",
            (run_id, step_key(agent, instruction), agent, instruction, result,
             time.time()))
        DB.commit()


def get_step(run_id: str, agent: str, instruction: str) -> Optional[str]:
    if not run_id:
        return None
    row = DB.execute(
        "SELECT result FROM run_steps WHERE run_id=? AND step_key=?",
        (run_id, step_key(agent, instruction))).fetchone()
    return row["result"] if row else None


def copy_steps(from_run: str, to_run: str) -> int:
    """Carry a failed run's finished work into its retry."""
    rows = DB.execute("SELECT step_key,agent,instruction,result FROM run_steps "
                      "WHERE run_id=?", (from_run,)).fetchall()
    for r in rows:
        DB.execute("INSERT OR REPLACE INTO run_steps "
                   "(run_id,step_key,agent,instruction,result,created) "
                   "VALUES (?,?,?,?,?,?)",
                   (to_run, r["step_key"], r["agent"], r["instruction"],
                    r["result"], time.time()))
    DB.commit()
    return len(rows)


# ---------------------------------------------------------------- trace
def add_trace(run_id: str, agent: str, kind: str, detail: str) -> None:
    with LOCK:
        DB.execute(
            "INSERT INTO trace (run_id,ts,agent,kind,detail) VALUES (?,?,?,?,?)",
            (run_id, time.time(), agent, kind, detail))
        DB.commit()


def get_trace(run_id: str) -> List[Dict[str, Any]]:
    rows = DB.execute(
        "SELECT ts,agent,kind,detail FROM trace WHERE run_id=? ORDER BY id",
        (run_id,)).fetchall()
    return [dict(r) for r in rows]
