"""Cross-feature read models: the whole instance at a glance.

These queries deliberately join across tables other features own. An admin
view that could only see one feature at a time would not be an admin view,
so the joins live here rather than being spread as half-answers elsewhere.
Nothing here writes.
"""
from __future__ import annotations

import json
import time
from typing import Any, Dict, List

from ...core.db import DB


def users() -> List[Dict[str, Any]]:
    rows = DB.execute(
        "SELECT u.id, u.username, u.created, u.last_login, u.is_admin,"
        " (SELECT COUNT(*) FROM teams t WHERE t.user_id = u.id) teams,"
        " (SELECT COUNT(*) FROM runs r WHERE r.user_id = u.id) runs"
        " FROM users u ORDER BY u.created").fetchall()
    return [dict(r) for r in rows]


def teams() -> List[Dict[str, Any]]:
    """Every team on the instance, with its owner and its agent roster."""
    rows = DB.execute(
        "SELECT t.id, t.name, t.created, t.runtime, t.runtime_ref, t.spec,"
        " u.username owner,"
        " (SELECT COUNT(*) FROM runs r WHERE r.team_id = t.id) runs,"
        " (SELECT MAX(r.created) FROM runs r WHERE r.team_id = t.id) last_run"
        " FROM teams t LEFT JOIN users u ON u.id = t.user_id"
        " ORDER BY t.created DESC").fetchall()
    out = []
    for r in rows:
        d = dict(r)
        spec = json.loads(d.pop("spec") or "{}")
        d["supervisor"] = (spec.get("main_agent") or {}).get("name", "supervisor")
        d["agents"] = [
            {"name": a.get("name"), "role": a.get("role"),
             "toolsets": a.get("toolsets") or [], "skills": a.get("skills") or [],
             "reasoning": a.get("reasoning")}
            for a in spec.get("sub_agents") or []
        ]
        out.append(d)
    return out


def runs(limit: int = 50) -> List[Dict[str, Any]]:
    rows = DB.execute(
        "SELECT r.id, r.message, r.status, r.created, r.finished, r.agent_calls,"
        " t.name team, u.username owner,"
        " (SELECT COUNT(*) FROM trace x WHERE x.run_id = r.id) events"
        " FROM runs r LEFT JOIN teams t ON t.id = r.team_id"
        " LEFT JOIN users u ON u.id = r.user_id"
        " ORDER BY r.created DESC LIMIT ?", (limit,)).fetchall()
    return [dict(r) for r in rows]


def stats() -> Dict[str, Any]:
    def q(sql, *args):
        return DB.execute(sql, args).fetchone()[0]

    return {
        "users": q("SELECT COUNT(*) FROM users"),
        "teams": q("SELECT COUNT(*) FROM teams"),
        "runs": q("SELECT COUNT(*) FROM runs"),
        "running_now": q("SELECT COUNT(*) FROM runs WHERE status='running'"),
        "runs_24h": q("SELECT COUNT(*) FROM runs WHERE created > ?",
                      time.time() - 86400),
    }
