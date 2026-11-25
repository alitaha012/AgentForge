from __future__ import annotations

import json
import time
from typing import Any, Dict, List, Optional

from ...core.db import DB, LOCK, nid

MAX_CASES = 20
STALE_AFTER_S = 3600


def _case(row) -> Dict[str, Any]:
    d = dict(row)
    d["criteria"] = json.loads(d.get("criteria") or "[]")
    return d


def count_cases(team_id: str) -> int:
    return DB.execute("SELECT COUNT(*) c FROM test_cases WHERE team_id=?",
                      (team_id,)).fetchone()["c"]


def create_case(team_id: str, name: str, message: str, criteria: List[str],
                attempts: int = 1) -> str:
    cid = nid()
    with LOCK:
        DB.execute("INSERT INTO test_cases (id,team_id,name,message,criteria,"
                   "attempts,created) VALUES (?,?,?,?,?,?,?)",
                   (cid, team_id, name, message,
                    json.dumps(criteria, ensure_ascii=False), attempts,
                    time.time()))
        DB.commit()
    return cid


def list_cases(team_id: str) -> List[Dict[str, Any]]:
    rows = DB.execute("SELECT * FROM test_cases WHERE team_id=? "
                      "ORDER BY created", (team_id,)).fetchall()
    return [_case(r) for r in rows]


def get_case(team_id: str, cid: str) -> Optional[Dict[str, Any]]:
    row = DB.execute("SELECT * FROM test_cases WHERE id=? AND team_id=?",
                     (cid, team_id)).fetchone()
    return _case(row) if row else None


def update_case(team_id: str, cid: str, name: str, message: str,
                criteria: List[str], attempts: int) -> bool:
    with LOCK:
        cur = DB.execute("UPDATE test_cases SET name=?, message=?, criteria=?, "
                         "attempts=? WHERE id=? AND team_id=?",
                         (name, message, json.dumps(criteria, ensure_ascii=False),
                          attempts, cid, team_id))
        DB.commit()
        return cur.rowcount == 1


def delete_case(team_id: str, cid: str) -> bool:
    with LOCK:
        cur = DB.execute("DELETE FROM test_cases WHERE id=? AND team_id=?",
                         (cid, team_id))
        DB.commit()
        return cur.rowcount == 1


# ---- test runs --------------------------------------------------------------

def _run(row) -> Dict[str, Any]:
    d = dict(row)
    d["summary"] = json.loads(d.get("summary") or "{}")
    d["results"] = json.loads(d.get("results") or "[]")
    return d


def start_test_run(team_id: str, version: int) -> str:
    tid = nid()
    with LOCK:
        DB.execute("INSERT INTO test_runs (id,team_id,version,status,started,"
                   "finished,summary,results) VALUES (?,?,?,?,?,?,?,?)",
                   (tid, team_id, version, "running", time.time(), None,
                    "{}", "[]"))
        DB.commit()
    return tid


def save_progress(test_run_id: str, results: List[Dict[str, Any]]) -> None:
    with LOCK:
        DB.execute("UPDATE test_runs SET results=? WHERE id=?",
                   (json.dumps(results, ensure_ascii=False), test_run_id))
        DB.commit()


def finish_test_run(test_run_id: str, status: str, summary: Dict[str, Any],
                    results: List[Dict[str, Any]]) -> None:
    with LOCK:
        DB.execute("UPDATE test_runs SET status=?, finished=?, summary=?, "
                   "results=? WHERE id=?",
                   (status, time.time(), json.dumps(summary, ensure_ascii=False),
                    json.dumps(results, ensure_ascii=False), test_run_id))
        DB.commit()


def request_stop(test_run_id: str) -> bool:
    with LOCK:
        cur = DB.execute("UPDATE test_runs SET status='stopping' WHERE id=? "
                         "AND status='running'", (test_run_id,))
        DB.commit()
        return cur.rowcount == 1


def is_stopping(test_run_id: str) -> bool:
    row = DB.execute("SELECT status FROM test_runs WHERE id=?",
                     (test_run_id,)).fetchone()
    return bool(row and row["status"] == "stopping")


def get_test_run(team_id: str, test_run_id: str) -> Optional[Dict[str, Any]]:
    row = DB.execute("SELECT * FROM test_runs WHERE id=? AND team_id=?",
                     (test_run_id, team_id)).fetchone()
    return _run(row) if row else None


def list_test_runs(team_id: str, limit: int = 10) -> List[Dict[str, Any]]:
    rows = DB.execute("SELECT id, version, status, started, finished, summary "
                      "FROM test_runs WHERE team_id=? ORDER BY started DESC "
                      "LIMIT ?", (team_id, limit)).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["summary"] = json.loads(d.get("summary") or "{}")
        out.append(d)
    return out


def previous_finished(team_id: str, before: float) -> Optional[Dict[str, Any]]:
    row = DB.execute("SELECT * FROM test_runs WHERE team_id=? AND status='done' "
                     "AND started<? ORDER BY started DESC LIMIT 1",
                     (team_id, before)).fetchone()
    return _run(row) if row else None


def active_test_run(team_id: str) -> Optional[str]:
    """The id of a suite still running for this team. One that has sat
    'running' for over an hour belonged to a server that went away, so it
    is closed off rather than blocking every later run."""
    with LOCK:
        DB.execute("UPDATE test_runs SET status='interrupted', finished=? "
                   "WHERE status IN ('running','stopping') AND started<?",
                   (time.time(), time.time() - STALE_AFTER_S))
        DB.commit()
    row = DB.execute("SELECT id FROM test_runs WHERE team_id=? AND status IN "
                     "('running','stopping') ORDER BY started DESC LIMIT 1",
                     (team_id,)).fetchone()
    return row["id"] if row else None


def reconcile_stuck() -> int:
    """At startup nothing is running, so any suite marked running was cut
    off by a restart."""
    with LOCK:
        cur = DB.execute("UPDATE test_runs SET status='interrupted', finished=? "
                         "WHERE status IN ('running','stopping')", (time.time(),))
        DB.commit()
        return cur.rowcount
