"""One agent at a time: edit it, remove it, read or rewrite its memory."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException

from ..auth.dependencies import current_user
from ..tools.registry import REGISTRY
from ..workspace import jail
from . import builder, repository
from .models import AgentEditIn, MemoryIn
from .router import team_or_404
from .schema import TeamSpec, remove_agent, validate_spec

router = APIRouter(prefix="/api/teams/{team_id}/agents", tags=["agents"])


@router.patch("/{agent_name}")
def edit_agent(team_id: str, agent_name: str, body: AgentEditIn,
               user: dict = Depends(current_user)) -> Dict[str, Any]:
    """Rename, re-voice, re-tier or change the memory setting of one agent.

    Rewrites that agent's AGENTS.md so Hermes picks the change up on its next
    run. The agent's own memory file is never touched.
    """
    team = team_or_404(team_id, user)
    spec = TeamSpec.model_validate(team["spec"])

    if spec.main_agent.name == agent_name:
        target = spec.main_agent
    else:
        target = next((a for a in spec.sub_agents if a.name == agent_name), None)
    if target is None:
        raise HTTPException(404, "No such agent on this team.")

    for field in ("nickname", "personality", "memory_enabled", "model_tier"):
        value = getattr(body, field)
        if value is not None:
            setattr(target, field, value)

    issues = validate_spec(spec, REGISTRY)
    if any(i.level == "error" for i in issues):
        raise HTTPException(422, "; ".join(i.message for i in issues
                                           if i.level == "error"))

    built = builder.build(spec, user["username"])     # leaves memory.md alone
    repository.update_team_spec(team_id, spec.model_dump(by_alias=True))
    return {"saved": True, "agent": target.model_dump(by_alias=True),
            "built": built, "issues": [i.model_dump() for i in issues]}


@router.delete("/{agent_name}")
def delete_agent(team_id: str, agent_name: str,
                 user: dict = Depends(current_user)) -> Dict[str, Any]:
    """Remove one sub-agent from a team, for good.

    The chart is repaired first (reports promoted, dangling `manages` entries
    and handoff rules dropped) and the result is validated before anything is
    written. If the team would not be valid without this agent, nothing
    changes and the reason is returned — better to refuse than to leave a
    team that cannot run.
    """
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
    """Where this agent's memory actually is.

    It used to be in the agent's own folder. --in points at the workspace
    now and the trust layer refuses anything outside it, so that is where
    the agent writes -- and an editor pointed at the old place would show
    the user a file no agent has read since.
    """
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
    """The memory is the user's to prune as much as the agent's to write."""
    team = team_or_404(team_id, user)
    d = Path(builder.agent_dir(team["name"], agent_name, user["username"]))
    if not d.is_dir():
        raise HTTPException(404, "No such agent on this team.")
    path = _memory_file(team, agent_name, user["username"])
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body.content[:40000], encoding="utf-8")
    return {"saved": True}
