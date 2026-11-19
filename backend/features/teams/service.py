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
    issues = validate_spec(spec, REGISTRY)
    if any(i.level == "error" for i in issues):
        return {"created": False, "issues": [i.model_dump() for i in issues]}

    owner = user["username"]
    denied = trust.policy_violations(spec, accounts.allowed_toolsets(user["id"]))
    if denied:
        raise HTTPException(403, " ".join(denied))

    built = builder.build(spec, owner)
    runtime_ref = ORCHESTRATOR.create_team(spec, owner)
    team_id = repository.save_team(session_id,
                                   spec.model_dump(by_alias=True),
                                   ORCHESTRATOR.name, runtime_ref, user["id"])
    adopted = jail.adopt_staged(owner, session_id, spec.team_name)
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
    owner = user["username"]
    removed = builder.remove_team_dir(team["name"], owner)
    if not removed and Path(builder.team_dir(team["name"], owner)).is_dir():
        raise HTTPException(
            500, "The team's folder could not be removed, so nothing was "
                 "deleted. A file in it may be open in another program.")

    counts = repository.delete_team(team["id"], user["id"]) or {}
    return {"deleted": team["name"], "folder_removed": removed, **counts}
