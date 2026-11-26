from __future__ import annotations

import hashlib
import time
from typing import Any, Dict, List, Optional

from ...core.db import DB, LOCK, nid


def start_run(team_id: str, message: str, user_id: str = "",
              source: str = "manual") -> str:
    """source is "manual" for something a person typed into the chat and
    "auto" for a schedule or webhook; only manual turns count as part of the
    conversation the team can look back on."""
    rid = nid()
    with LOCK:
        DB.execute("INSERT INTO runs (id,team_id,message,answer,created,"
                   "finished,user_id,status,agent_calls,source) "
                   "VALUES (?,?,?,?,?,?,?,?,?,?)",
                   (rid, team_id, message, None, time.time(), None, user_id,
                    "running", 0, source))
        DB.commit()
    return rid


def tag_run(run_id: str, replay_of: str = "",
            spec_version: Optional[int] = None) -> None:
    """Note on the run row which earlier run it repeats and which saved
    version of the team's setup it ran with, so two runs can be compared."""
    with LOCK:
        if replay_of:
            DB.execute("UPDATE runs SET replay_of=? WHERE id=?",
                       (replay_of, run_id))
        if spec_version is not None:
            DB.execute("UPDATE runs SET spec_version=? WHERE id=?",
                       (spec_version, run_id))
        DB.commit()


def recent_turns(team_id: str, user_id: str, limit: int = 6,
                 budget: int = 6000) -> List[tuple]:
    """The last few finished chat turns with this team, oldest first, as
    (message, answer) pairs, so a follow-up can refer back to them. Answers
    are clipped and the whole set kept under `budget` characters (dropping
    the oldest first) so a long chat can't crowd out the actual task."""
    if limit <= 0:
        return []
    rows = DB.execute(
        "SELECT message, answer FROM runs WHERE team_id=? AND user_id=? "
        "AND status='done' AND source='manual' AND answer IS NOT NULL "
        "AND answer != '' ORDER BY created DESC LIMIT ?",
        (team_id, user_id, limit)).fetchall()
    turns, used = [], 0
    for r in rows:  # newest first, so the budget is spent on the latest
        q, a = (r["message"] or "")[:1000], (r["answer"] or "")[:1500]
        if used + len(q) + len(a) > budget and turns:
            break
        used += len(q) + len(a)
        turns.append((q, a))
    return list(reversed(turns))


def finish_run(run_id: str, answer: str, status: str = "") -> None:
    if not status:
        status = "done" if answer else "failed"
    with LOCK:
        DB.execute("UPDATE runs SET answer=?, finished=?, status=? WHERE id=?",
                   (answer, time.time(), status, run_id))
        DB.commit()


def set_stop_reason(run_id: str, reason: str) -> None:
    with LOCK:
        DB.execute("UPDATE runs SET stop_reason=? WHERE id=?", (reason, run_id))
        DB.commit()


def bump_run_agents(run_id: str) -> None:
    with LOCK:
        DB.execute(
            "UPDATE runs SET agent_calls = COALESCE(agent_calls,0)+1 WHERE id=?",
            (run_id,))
        DB.commit()


def add_run_usage(run_id: str, usage: Dict[str, Any]) -> None:
    """Accumulate the real token/cost figures the hermes CLI reported for
    this run (see runtimes.hermes.drain_usage) into the run row. A run can
    call the CLI many times -- supervisor turns, parallel fan-out workers --
    so this adds to whatever is already stored rather than replacing it, and
    is safe to call more than once for the same run."""
    if not run_id or not usage:
        return
    with LOCK:
        DB.execute(
            "UPDATE runs SET "
            "input_tokens = COALESCE(input_tokens,0)+?, "
            "output_tokens = COALESCE(output_tokens,0)+?, "
            "cache_read_tokens = COALESCE(cache_read_tokens,0)+?, "
            "estimated_cost_usd = COALESCE(estimated_cost_usd,0)+?, "
            "cost_status = COALESCE(?, cost_status) "
            "WHERE id=?",
            (usage.get("input_tokens", 0) or 0,
             usage.get("output_tokens", 0) or 0,
             usage.get("cache_read_tokens", 0) or 0,
             usage.get("estimated_cost_usd", 0) or 0,
             usage.get("cost_status") or None,
             run_id))
        DB.commit()


def get_run(run_id: str, user_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
    sql = "SELECT * FROM runs WHERE id=?"
    args: tuple = (run_id,)
    if user_id is not None:
        sql += " AND user_id=?"
        args += (user_id,)
    row = DB.execute(sql, args).fetchone()
    return dict(row) if row else None


def list_runs(user_id: str, limit: int = 50) -> List[Dict[str, Any]]:
    rows = DB.execute(
        "SELECT r.id, r.team_id, t.name AS team_name, r.message, r.status,"
        " r.created, r.finished, r.agent_calls, r.input_tokens,"
        " r.output_tokens, r.cache_read_tokens, r.estimated_cost_usd,"
        " r.cost_status, r.replay_of, r.spec_version"
        " FROM runs r LEFT JOIN teams t ON t.id = r.team_id"
        " WHERE r.user_id=? OR t.user_id=? OR r.team_id IN"
        " (SELECT team_id FROM team_members WHERE user_id=?)"
        " ORDER BY r.created DESC LIMIT ?",
        (user_id, user_id, user_id, limit)).fetchall()
    return [dict(r) for r in rows]


def run_owner(run_id: str) -> Optional[str]:
    row = DB.execute(
        "SELECT t.user_id u FROM runs r JOIN teams t ON t.id = r.team_id"
        " WHERE r.id = ?", (run_id,)).fetchone()
    return row["u"] if row else None


def step_key(agent: str, instruction: str) -> str:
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
    rows = DB.execute("SELECT step_key,agent,instruction,result FROM run_steps "
                      "WHERE run_id=?", (from_run,)).fetchall()
    with LOCK:
        for r in rows:
            DB.execute("INSERT OR REPLACE INTO run_steps "
                       "(run_id,step_key,agent,instruction,result,created) "
                       "VALUES (?,?,?,?,?,?)",
                       (to_run, r["step_key"], r["agent"], r["instruction"],
                        r["result"], time.time()))
        DB.commit()
    return len(rows)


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


def request_cancel(run_id: str) -> bool:
    """Flag a run for cancellation. Returns False if the run is unknown or
    already finished, so the caller can tell the difference from a run that
    genuinely got the signal."""
    with LOCK:
        row = DB.execute("SELECT status FROM runs WHERE id=?",
                         (run_id,)).fetchone()
        if not row or row["status"] != "running":
            return False
        DB.execute("UPDATE runs SET cancel_requested=1 WHERE id=?", (run_id,))
        DB.commit()
    return True


def is_cancel_requested(run_id: str) -> bool:
    if not run_id:
        return False
    row = DB.execute("SELECT cancel_requested FROM runs WHERE id=?",
                     (run_id,)).fetchone()
    return bool(row and row["cancel_requested"])


def reconcile_stuck_runs() -> int:
    """Called once on startup. A run still marked "running" at process start
    cannot really be running -- the process that was driving it is gone --
    so it is relabelled rather than left to poll forever in a dashboard."""
    # A test suite cut off by the same restart is closed off here too.
    try:
        from ..evals import repository as _evals
        _evals.reconcile_stuck()
    except Exception:
        pass
    with LOCK:
        cur = DB.execute(
            "UPDATE runs SET status='interrupted', finished=COALESCE(finished,?)"
            " WHERE status='running'", (time.time(),))
        DB.commit()
        return cur.rowcount if cur.rowcount is not None else 0
