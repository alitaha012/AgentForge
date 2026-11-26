from __future__ import annotations

from pathlib import Path
from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException

from ..auth.dependencies import current_user
from ..tools.registry import REGISTRY
from ..workspace import jail
from . import builder, repository
from ...security import trust
from ..auth import repository as accounts
from .models import AgentEditIn, CloneAgentIn, MemoryIn
from .router import team_or_404
from .schema import TeamSpec, clone_agent, remove_agent, validate_spec

router = APIRouter(prefix="/api/teams/{team_id}/agents", tags=["agents"])


@router.patch("/{agent_name}")
def edit_agent(team_id: str, agent_name: str, body: AgentEditIn,
               user: dict = Depends(current_user)) -> Dict[str, Any]:
    team = team_or_404(team_id, user)
    spec = TeamSpec.model_validate(team["spec"])

    if spec.main_agent.name == agent_name:
        target = spec.main_agent
    else:
        target = next((a for a in spec.sub_agents if a.name == agent_name), None)
    if target is None:
        raise HTTPException(404, "No such agent on this team.")

    is_main = spec.main_agent.name == agent_name
    sub_only = ("role", "toolsets", "skills", "model_tier", "model", "provider",
                "active", "department")
    for field in ("nickname", "personality", "memory_enabled", "model_tier",
                  "role", "system_prompt", "toolsets", "skills", "reasoning",
                  "timeout_s", "model", "provider", "active", "department"):
        value = getattr(body, field)
        if value is None:
            continue
        if is_main and field in sub_only:
            if field == "active":
                raise HTTPException(400, "The supervisor cannot be deactivated; "
                                         "it is the team.")
            continue
        if field in ("timeout_s",) and not 0 <= value <= 3600:
            raise HTTPException(422, "timeout_s must be between 0 and 3600.")
        setattr(target, field, value)

    # Re-run the field validators (reasoning level, tier, names...) on the
    # edited copy, and make sure the edit does not hand out tools its owner
    # is not allowed to give.
    try:
        spec = TeamSpec.model_validate(spec.model_dump(by_alias=True))
    except Exception as e:
        raise HTTPException(422, f"Invalid agent settings: {e}")
    denied = trust.policy_violations(spec, accounts.allowed_toolsets(user["id"]))
    if denied:
        raise HTTPException(403, " ".join(denied))
    target = (spec.main_agent if is_main
              else next(a for a in spec.sub_agents if a.name == agent_name))

    issues = validate_spec(spec, REGISTRY)
    if any(i.level == "error" for i in issues):
        raise HTTPException(422, "; ".join(i.message for i in issues
                                           if i.level == "error"))

    built = builder.build(spec, user["username"])
    repository.update_team_spec(team_id, spec.model_dump(by_alias=True))
    return {"saved": True, "agent": target.model_dump(by_alias=True),
            "built": built, "issues": [i.model_dump() for i in issues]}


@router.post("/{agent_name}/clone")
def clone_agent_route(team_id: str, agent_name: str, body: CloneAgentIn,
                      user: dict = Depends(current_user)) -> Dict[str, Any]:
    """Add a copy of an agent to the same team (its memory is not copied)."""
    team = team_or_404(team_id, user)
    spec = TeamSpec.model_validate(team["spec"])
    try:
        copy = clone_agent(spec, agent_name, body.name, body.nickname)
    except KeyError:
        raise HTTPException(404, "No such agent on this team.")
    except ValueError as e:
        raise HTTPException(400, str(e))
    issues = validate_spec(spec, REGISTRY)
    errors = [i.message for i in issues if i.level == "error"]
    if errors:
        raise HTTPException(422, "Cannot clone: " + "; ".join(errors))
    built = builder.build(spec, user["username"])
    repository.update_team_spec(team_id, spec.model_dump(by_alias=True),
                                note=f"cloned {agent_name} as {copy.name}")
    return {"cloned": copy.name, "agent": copy.model_dump(by_alias=True),
            "built": built, "issues": [i.model_dump() for i in issues]}


@router.delete("/{agent_name}")
def delete_agent(team_id: str, agent_name: str,
                 user: dict = Depends(current_user)) -> Dict[str, Any]:
    team = team_or_404(team_id, user)
    spec = TeamSpec.model_validate(team["spec"])

    if spec.main_agent.name == agent_name:
        raise HTTPException(
            400, "The supervisor cannot be deleted; it is the team. Delete "
                 "the team instead, or build a new one.")
    if not any(a.name == agent_name for a in spec.sub_agents):
        raise HTTPException(404, "No such agent on this team.")
    if len(spec.sub_agents) <= 1:
        raise HTTPException(
            400, "This is the team's last agent. A supervisor with nobody to "
                 "delegate to cannot run.")

    notes = remove_agent(spec, agent_name)

    issues = validate_spec(spec, REGISTRY)
    errors = [i.message for i in issues if i.level == "error"]
    if errors:
        raise HTTPException(422, "Cannot remove that agent: " + "; ".join(errors))

    built = builder.build(spec, user["username"])
    removed = builder.remove_agent_dir(team["name"], agent_name,
                                       user["username"])
    repository.update_team_spec(team_id, spec.model_dump(by_alias=True))
    return {"deleted": agent_name, "folder_removed": removed,
            "changes": notes, "built": built,
            "agents": [a.name for a in spec.sub_agents],
            "issues": [i.model_dump() for i in issues]}


def _memory_file(team: dict, agent_name: str, owner: str) -> Path:
    return Path(jail.ensure(owner, team["name"])) / builder.memory_path(
        agent_name)


@router.get("/{agent_name}/memory")
def read_agent_memory(team_id: str, agent_name: str,
                      user: dict = Depends(current_user)) -> Dict[str, Any]:
    team = team_or_404(team_id, user)
    path = _memory_file(team, agent_name, user["username"])
    return {"exists": path.is_file(),
            "content": path.read_text(encoding="utf-8") if path.is_file() else "",
            "path": str(path)}


@router.put("/{agent_name}/memory")
def write_agent_memory(team_id: str, agent_name: str, body: MemoryIn,
                       user: dict = Depends(current_user)) -> Dict[str, Any]:
    team = team_or_404(team_id, user)
    d = Path(builder.agent_dir(team["name"], agent_name, user["username"]))
    if not d.is_dir():
        raise HTTPException(404, "No such agent on this team.")
    path = _memory_file(team, agent_name, user["username"])
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body.content[:40000], encoding="utf-8")
    return {"saved": True}
