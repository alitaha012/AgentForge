from __future__ import annotations

import time
from typing import Any, Dict, List, Optional

from ...core.db import DB, LOCK

MAX_DETAIL = 500


def record(user: Optional[Dict[str, Any]] = None, action: str = "",
           team_id: str = "", target: str = "", detail: str = "",
           status: int = 0, ip: str = "") -> None:
    """Add one line to the trail. Never raises: losing an audit line must not
    break the action it describes. Never put secrets in `detail`."""
    user = user or {}
    try:
        with LOCK:
            DB.execute(
                "INSERT INTO audit_log (ts,user_id,username,team_id,action,"
                "target,detail,status,ip) VALUES (?,?,?,?,?,?,?,?,?)",
                (time.time(), user.get("id", ""), user.get("username", ""),
                 team_id or "", action, (target or "")[:200],
                 (detail or "")[:MAX_DETAIL], int(status or 0), ip or ""))
            DB.commit()
    except Exception:
        pass


def list_events(user_id: str, is_admin: bool = False, limit: int = 100,
                team_id: str = "", action: str = "", before: int = 0,
                everything: bool = False) -> List[Dict[str, Any]]:
    """What a person may see: their own actions, plus anything anyone did to
    a team they own. An admin can ask for everything."""
    where, args = [], []
    if not (is_admin and everything):
        where.append("(a.user_id=? OR a.team_id IN "
                     "(SELECT id FROM teams WHERE user_id=?))")
        args += [user_id, user_id]
    if team_id:
        where.append("a.team_id=?")
        args.append(team_id)
    if action:
        where.append("a.action LIKE ?")
        args.append(action.replace("%", "") + "%")
    if before:
        where.append("a.id<?")
        args.append(int(before))
    sql = ("SELECT a.id,a.ts,a.username,a.team_id,t.name AS team_name,a.action,"
           "a.target,a.detail,a.status,a.ip FROM audit_log a "
           "LEFT JOIN teams t ON t.id=a.team_id"
           + (" WHERE " + " AND ".join(where) if where else "")
           + " ORDER BY a.id DESC LIMIT ?")
    args.append(max(1, min(int(limit), 500)))
    return [dict(r) for r in DB.execute(sql, args).fetchall()]
