from __future__ import annotations

import json
import time
from typing import Any, Dict, List, Optional

from ...core.db import DB, LOCK, nid


def save_team(sid: str, spec: Dict[str, Any], runtime: str, runtime_ref: str,
              user_id: str) -> str:
    tid = nid()
    with LOCK:
        DB.execute(
            "INSERT INTO teams (id,session_id,name,spec,runtime,runtime_ref,"
            "created,user_id) VALUES (?,?,?,?,?,?,?,?)",
            (tid, sid, spec.get("team_name", "team"),
             json.dumps(spec, ensure_ascii=False), runtime, runtime_ref,
             time.time(), user_id))
        DB.commit()
    return tid


def _setup_key(spec: Dict[str, Any]) -> str:
    """What makes two team setups the same: everything but the schedule,
    which changes for reasons unrelated to how the team behaves."""
    return json.dumps({k: v for k, v in (spec or {}).items() if k != "schedule"},
                      sort_keys=True, ensure_ascii=False)


def snapshot_version(tid: str, spec: Dict[str, Any], note: str = "") -> int:
    """Remember this setup and return its version number. A setup equal to
    the newest snapshot is not stored twice."""
    with LOCK:
        last = DB.execute("SELECT version, spec FROM team_versions WHERE "
                          "team_id=? ORDER BY version DESC LIMIT 1",
                          (tid,)).fetchone()
        if last and _setup_key(json.loads(last["spec"])) == _setup_key(spec):
            return last["version"]
        n = (last["version"] if last else 0) + 1
        DB.execute("INSERT INTO team_versions (id,team_id,version,spec,created,"
                   "note) VALUES (?,?,?,?,?,?)",
                   (nid(), tid, n, json.dumps(spec, ensure_ascii=False),
                    time.time(), note))
        DB.commit()
        return n


def list_versions(tid: str) -> List[Dict[str, Any]]:
    rows = DB.execute("SELECT version, created, note FROM team_versions "
                      "WHERE team_id=? ORDER BY version DESC", (tid,)).fetchall()
    return [dict(r) for r in rows]


def get_version(tid: str, version: int) -> Optional[Dict[str, Any]]:
    row = DB.execute("SELECT version, spec, created, note FROM team_versions "
                     "WHERE team_id=? AND version=?", (tid, version)).fetchone()
    if not row:
        return None
    out = dict(row)
    out["spec"] = json.loads(out["spec"])
    return out


def current_version(tid: str, spec: Dict[str, Any]) -> Optional[int]:
    """The version number of the live setup, if it has been snapshotted."""
    key = _setup_key(spec)
    for r in DB.execute("SELECT version, spec FROM team_versions WHERE "
                        "team_id=? ORDER BY version DESC", (tid,)):
        if _setup_key(json.loads(r["spec"])) == key:
            return r["version"]
    return None


def update_team_spec(tid: str, spec: Dict[str, Any], note: str = "") -> None:
    # Keep the setup being replaced, so an edit can be undone.
    old = DB.execute("SELECT spec FROM teams WHERE id=?", (tid,)).fetchone()
    if old and old["spec"]:
        try:
            before = json.loads(old["spec"])
            if _setup_key(before) != _setup_key(spec):
                snapshot_version(tid, before, note or "before an edit")
        except ValueError:
            pass
    with LOCK:
        DB.execute("UPDATE teams SET spec=? WHERE id=?",
                   (json.dumps(spec, ensure_ascii=False), tid))
        DB.commit()


def restore_version(tid: str, version: int) -> Optional[Dict[str, Any]]:
    """Put an earlier setup back. The live setup is kept first, so the
    restore itself can be undone, and the live schedule is left alone."""
    target = get_version(tid, version)
    live = get_team(tid)
    if not target or not live:
        return None
    spec = dict(target["spec"])
    spec["schedule"] = (live["spec"] or {}).get("schedule", spec.get("schedule"))
    update_team_spec(tid, spec, note=f"before restoring version {version}")
    return spec


def get_team(tid: str, user_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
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
        for rid in runs:
            DB.execute("DELETE FROM approvals WHERE run_id=?", (rid,))
        for table in ("team_versions", "test_cases", "test_runs", "team_memory",
                      "team_members"):
            DB.execute(f"DELETE FROM {table} WHERE team_id=?", (tid,))
        from ..knowledge import repository as _kb
        _kb.delete_team(tid)
        DB.execute("DELETE FROM runs WHERE team_id=?", (tid,))
        DB.execute("DELETE FROM teams WHERE id=?", (tid,))
        DB.commit()
    return {"runs": len(runs), "trace_rows": traces, "steps": steps}


def is_active(team: Optional[Dict[str, Any]]) -> bool:
    """A team is on unless it was switched off. Rows from before the switch
    existed read as on."""
    return bool(team) and team.get("active") != 0


def set_active(tid: str, active: bool) -> None:
    with LOCK:
        DB.execute("UPDATE teams SET active=? WHERE id=?",
                   (1 if active else 0, tid))
        DB.commit()


def set_project(tid: str, project: str) -> None:
    with LOCK:
        DB.execute("UPDATE teams SET project=? WHERE id=?", (project, tid))
        DB.commit()


def name_taken(user_id: str, name: str) -> bool:
    row = DB.execute(
        "SELECT 1 FROM teams WHERE user_id=? AND lower(name)=lower(?)",
        (user_id, name)).fetchone()
    return bool(row)


def add_member(tid: str, user_id: str, role: str, added_by: str) -> None:
    with LOCK:
        DB.execute("INSERT OR REPLACE INTO team_members "
                   "(team_id,user_id,role,added_by,created) VALUES (?,?,?,?,?)",
                   (tid, user_id, role, added_by, time.time()))
        DB.commit()


def remove_member(tid: str, user_id: str) -> bool:
    with LOCK:
        n = DB.execute("DELETE FROM team_members WHERE team_id=? AND user_id=?",
                       (tid, user_id)).rowcount
        DB.commit()
    return bool(n)


def list_members(tid: str) -> List[Dict[str, Any]]:
    rows = DB.execute(
        "SELECT u.username, m.role, m.created FROM team_members m "
        "JOIN users u ON u.id=m.user_id WHERE m.team_id=? ORDER BY m.created",
        (tid,)).fetchall()
    return [dict(r) for r in rows]


def list_teams(user_id: Optional[str] = None) -> List[Dict[str, Any]]:
    cols = "id,name,runtime,created,COALESCE(active,1) AS active"
    if user_id is not None:
        rows = DB.execute(
            "SELECT t.id,t.name,t.runtime,t.created,COALESCE(t.active,1) AS active,"
            " 'owner' AS role, '' AS owner FROM teams t WHERE t.user_id=? "
            "UNION ALL "
            "SELECT t.id,t.name,t.runtime,t.created,COALESCE(t.active,1),"
            " m.role, COALESCE(u.username,'') FROM team_members m "
            "JOIN teams t ON t.id=m.team_id LEFT JOIN users u ON u.id=t.user_id "
            "WHERE m.user_id=? ORDER BY created DESC", (user_id, user_id)
        ).fetchall()
        return [dict(r) for r in rows]
    if user_id is None:
        rows = DB.execute(
            f"SELECT {cols} FROM teams ORDER BY created DESC"
        ).fetchall()
    else:
        rows = DB.execute(
            f"SELECT {cols} FROM teams WHERE user_id=?"
            " ORDER BY created DESC", (user_id,)).fetchall()
    return [dict(r) for r in rows]


def list_teams_with_schedule() -> List[Dict[str, Any]]:
    """Every team, across every user -- for the scheduler's own internal
    poll only. Never exposed through an HTTP endpoint, so there is no
    per-user filtering here (the scheduler has to see everyone's teams to
    know whose are due)."""
    rows = DB.execute(
        "SELECT id,name,user_id,spec,last_scheduled_run FROM teams"
        " WHERE COALESCE(active,1)=1"
    ).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["spec"] = json.loads(d["spec"])
        out.append(d)
    return out


def set_last_scheduled_run(tid: str, ts: float) -> None:
    with LOCK:
        DB.execute("UPDATE teams SET last_scheduled_run=? WHERE id=?", (ts, tid))
        DB.commit()


# Webhook config lives in its own columns, never inside the versioned `spec`
# JSON blob: the spec is what exportTeam() downloads wholesale and what a
# rebuilt team overwrites, so a secret stored there would be handed out by
# "Download spec" and silently reset by every team edit. Only the token's
# hash is ever stored (see auth.service.token_hash -- the same HMAC used for
# session tokens); the plaintext is shown to the owner once, at rotation
# time, and never again.

def set_webhook_token(tid: str, token_hash: str) -> None:
    """Rotating replaces the stored hash and turns the webhook on. An old
    token stops working the instant this runs -- there is no grace period."""
    with LOCK:
        DB.execute(
            "UPDATE teams SET webhook_token_hash=?, webhook_enabled=1 WHERE id=?",
            (token_hash, tid))
        DB.commit()


def set_webhook_enabled(tid: str, enabled: bool) -> None:
    with LOCK:
        DB.execute("UPDATE teams SET webhook_enabled=? WHERE id=?",
                   (1 if enabled else 0, tid))
        DB.commit()


def set_webhook_message(tid: str, message: str) -> None:
    with LOCK:
        DB.execute("UPDATE teams SET webhook_message=? WHERE id=?",
                   (message, tid))
        DB.commit()


def webhook_info(tid: str, user_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """The owner-facing status: whether it's on and what message it sends.
    Deliberately never includes the hash -- callers that need to verify a
    presented token read it straight off get_team() instead."""
    team = get_team(tid, user_id)
    if team is None:
        return None
    return {"enabled": bool(team.get("webhook_enabled")),
            "configured": bool(team.get("webhook_token_hash")),
            "message": team.get("webhook_message") or ""}


# Result delivery (outbound callback) config, same reasoning as the webhook
# columns above: its own columns, never inside the exportable spec. Unlike the
# inbound token, the signing secret has to be stored in plaintext -- we must
# be able to compute an HMAC with it on every delivery -- so it is only ever
# handed to the owner (on set/rotate) and stripped from every team response.

def set_delivery(tid: str, url: str, secret: Optional[str]) -> None:
    """Set (or clear, with url="") the delivery URL. A secret is only
    replaced when one is passed; clearing the URL also clears the secret."""
    with LOCK:
        if not url:
            DB.execute("UPDATE teams SET delivery_url='', delivery_secret=NULL,"
                       " delivery_last='' WHERE id=?", (tid,))
        elif secret is not None:
            DB.execute("UPDATE teams SET delivery_url=?, delivery_secret=? "
                       "WHERE id=?", (url, secret, tid))
        else:
            DB.execute("UPDATE teams SET delivery_url=? WHERE id=?", (url, tid))
        DB.commit()


def set_delivery_last(tid: str, text: str) -> None:
    with LOCK:
        DB.execute("UPDATE teams SET delivery_last=? WHERE id=?",
                   (text[:300], tid))
        DB.commit()


def delivery_info(tid: str, user_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """Owner-facing status. Never includes the signing secret."""
    team = get_team(tid, user_id)
    if team is None:
        return None
    return {"url": team.get("delivery_url") or "",
            "configured": bool(team.get("delivery_url")),
            "last": team.get("delivery_last") or ""}


# When the team's saved tests run by themselves. Its own columns, apart from
# the work schedule that lives in the spec: a test schedule is about checking
# the team, and must survive the spec being edited, restored or re-imported.
def tests_schedule(team: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    try:
        data = json.loads((team or {}).get("tests_schedule") or "{}")
    except ValueError:
        data = {}
    return data if isinstance(data, dict) else {}


def set_tests_schedule(tid: str, sched: Dict[str, Any]) -> None:
    with LOCK:
        DB.execute("UPDATE teams SET tests_schedule=? WHERE id=?",
                   (json.dumps(sched), tid))
        DB.commit()


def set_tests_last_run(tid: str, ts: float) -> None:
    with LOCK:
        DB.execute("UPDATE teams SET tests_last_run=? WHERE id=?", (ts, tid))
        DB.commit()


def list_teams_with_tests_schedule() -> List[Dict[str, Any]]:
    """Every team that has a test schedule saved, across all users -- for
    the scheduler's own poll only, never behind an endpoint."""
    rows = DB.execute("SELECT id,name,user_id,spec,tests_schedule,tests_last_run"
                      " FROM teams WHERE tests_schedule != '' AND "
                      "tests_schedule IS NOT NULL").fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["spec"] = json.loads(d["spec"])
        d["tests_schedule"] = tests_schedule(d)
        out.append(d)
    return out


# Which agents pause for a human decision before they run. Its own column,
# like the webhook/delivery settings: a regenerated or re-imported spec must
# not silently switch a safety gate off.
def approval_agents(team: Optional[Dict[str, Any]]) -> List[str]:
    if not team:
        return []
    try:
        names = json.loads(team.get("approval_agents") or "[]")
    except ValueError:
        return []
    return [n for n in names if isinstance(n, str)]


def set_approval_agents(tid: str, names: List[str]) -> None:
    with LOCK:
        DB.execute("UPDATE teams SET approval_agents=? WHERE id=?",
                   (json.dumps(names), tid))
        DB.commit()
