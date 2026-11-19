"""Building a team, and taking one apart.

The work that is neither a route nor a query: validate, check the grants
this account is allowed to make, write the agents to disk, register the team
with the runtime, and record it.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict

from fastapi import HTTPException

from ...container import ORCHESTRATOR
from ...security import trust
from ..auth import repository as accounts
from ..tools.registry import REGISTRY
from ..workspace import jail
from ..workspace import provenance
from . import builder, repository
from .schema import TeamSpec, validate_spec


def create_team(spec: TeamSpec, session_id: str, user: dict) -> Dict[str, Any]:
    """Turn a confirmed spec into agents on disk and a team in the database."""
    issues = validate_spec(spec, REGISTRY)
    if any(i.level == "error" for i in issues):
        return {"created": False, "issues": [i.model_dump() for i in issues]}

    owner = user["username"]
    # What this account may grant, checked before anything is written.
    denied = trust.policy_violations(spec, accounts.allowed_toolsets(user["id"]))
    if denied:
        raise HTTPException(403, " ".join(denied))

    built = builder.build(spec, owner)                    # agents to disk
    runtime_ref = ORCHESTRATOR.create_team(spec, owner)   # register with runtime
    team_id = repository.save_team(session_id,
                                   spec.model_dump(by_alias=True),
                                   ORCHESTRATOR.name, runtime_ref, user["id"])
    # Anything dropped into the chat during the interview belongs to this
    # team now, so it is waiting in the workspace on the very first run.
    adopted = jail.adopt_staged(owner, session_id, spec.team_name)
    # These came from the person, so the workspace starts with a record of
    # what is source material. Anything else that appears is output.
    provenance.record_supplied(builder.team_dir(spec.team_name, owner),
                               adopted)
    return {
        "created": True,
        "team_id": team_id,
        "runtime": ORCHESTRATOR.name,
        "runtime_ref": runtime_ref,
        "built": built,
        "adopted_files": adopted,
        "issues": [i.model_dump() for i in issues],
    }


def delete_team(team: dict, user: dict) -> Dict[str, Any]:
    """Remove a team's folder first, its rows second.

    If the folder cannot be removed, nothing is deleted from the database
    either, so the team is still listed and the person can try again — the
    opposite order would leave files on disk that nothing in the app can
    reach or clean up.
    """
    owner = user["username"]
    removed = builder.remove_team_dir(team["name"], owner)
    if not removed and Path(builder.team_dir(team["name"], owner)).is_dir():
        raise HTTPException(
            500, "The team's folder could not be removed, so nothing was "
                 "deleted. A file in it may be open in another program.")

    counts = repository.delete_team(team["id"], user["id"]) or {}
    return {"deleted": team["name"], "folder_removed": removed, **counts}
