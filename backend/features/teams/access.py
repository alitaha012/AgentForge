"""Who may do what on a team.

A team has one owner (teams.user_id) and any number of members the owner has
shared it with. Roles, lowest to highest:

    viewer    read the team, its runs and their traces
    operator  also start runs, cancel them and answer approval requests
    owner     everything: edit, share, switch off, delete

Anyone with no role gets a 404, never a 403, so a team's existence is not
revealed to people it is not shared with. Everything that edits the team
itself (agents, settings, knowledge, memory, files) stays owner-only.
"""
from __future__ import annotations

from typing import Any, Dict, Optional, Tuple

from fastapi import HTTPException

from ...core.db import DB

RANK = {"viewer": 1, "operator": 2, "owner": 3}
MEMBER_ROLES = ("viewer", "operator")


def role_in(team_id: str, user_id: str) -> Optional[str]:
    row = DB.execute("SELECT user_id FROM teams WHERE id=?", (team_id,)).fetchone()
    if not row:
        return None
    if row["user_id"] == user_id:
        return "owner"
    m = DB.execute("SELECT role FROM team_members WHERE team_id=? AND user_id=?",
                   (team_id, user_id)).fetchone()
    return m["role"] if m and m["role"] in RANK else None


def run_role(run_id: str, user_id: str) -> Optional[str]:
    row = DB.execute("SELECT team_id FROM runs WHERE id=?", (run_id,)).fetchone()
    return role_in(row["team_id"], user_id) if row else None


def allows(role: Optional[str], need: str) -> bool:
    return RANK.get(role or "", 0) >= RANK[need]


def check(role: Optional[str], need: str, what: str = "team") -> str:
    if role is None:
        raise HTTPException(404, f"No such {what}.")
    if not allows(role, need):
        raise HTTPException(
            403, f"Your role on this {what} is {role}; this needs {need}.")
    return role


def require(team_id: str, user: Dict[str, Any],
            need: str = "viewer") -> Tuple[Dict[str, Any], str]:
    from . import repository
    role = check(role_in(team_id, user["id"]), need)
    return repository.get_team(team_id), role


def require_run(run_id: str, user: Dict[str, Any], need: str = "viewer") -> str:
    return check(run_role(run_id, user["id"]), need, "run")
