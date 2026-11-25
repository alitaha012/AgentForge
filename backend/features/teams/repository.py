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


def list_teams_with_schedule() -> List[Dict[str, Any]]:
    """Every team, across every user -- for the scheduler's own internal
    poll only. Never exposed through an HTTP endpoint, so there is no
    per-user filtering here (the scheduler has to see everyone's teams to
    know whose are due)."""
    rows = DB.execute(
        "SELECT id,name,user_id,spec,last_scheduled_run FROM teams"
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
