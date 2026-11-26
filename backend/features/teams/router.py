from __future__ import annotations

from typing import Any, Dict, List

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from ..auth.dependencies import current_user
from ..evals.router import router as evals_router
from ..runs import approvals
from .. import audit
from ..auth import repository as accounts
from . import access, repository, service
from ..tools.registry import REGISTRY
from .models import ActiveIn, CloneTeamIn, MemberIn, ProjectIn
from .schema import validate_spec
from .schema import Schedule, TeamSpec, org_chart
from ..memory import scopes as memory_scopes

router = APIRouter(prefix="/api/teams", tags=["teams"])
router.include_router(evals_router, prefix="/{team_id}")


def team_or_404(team_id: str, user: dict) -> dict:
    team = repository.get_team(team_id, user["id"])
    if not team:
        raise HTTPException(404, "No such team.")
    return team


@router.get("")
def list_teams(user: dict = Depends(current_user)) -> Dict[str, Any]:
    return {"teams": repository.list_teams(user["id"])}


@router.put("/{team_id}/project")
def set_team_project(team_id: str, body: ProjectIn,
                     user: dict = Depends(current_user)) -> Dict[str, Any]:
    """Put this team in a project (a name shared by several of your teams),
    or take it out with an empty name. Teams in a project share its memory."""
    team_or_404(team_id, user)
    name = memory_scopes.project_name(body.project)
    repository.set_project(team_id, name)
    audit.record(user, "team.project", team_id=team_id, target=name or "(none)")
    return {"project": name}


@router.get("/{team_id}/org")
def team_org(team_id: str, user: dict = Depends(current_user)) -> Dict[str, Any]:
    team, _role = access.require(team_id, user, "viewer")
    return org_chart(TeamSpec.model_validate(team["spec"]))


@router.get("/{team_id}")
def team_detail(team_id: str, user: dict = Depends(current_user)) -> Dict[str, Any]:
    # A hash isn't reversible to the plaintext token, and only the team's
    # own owner can reach this endpoint at all -- but it never needs to
    # leave the server, so strip it rather than rely on that alone.
    team, role = access.require(team_id, user, "viewer")
    team = dict(team)
    team["role"] = role
    team.pop("webhook_token_hash", None)
    # The delivery signing secret is stored in plaintext (it has to be, to
    # sign), so it must never ride along in any team response.
    team.pop("delivery_secret", None)
    return team


@router.delete("/{team_id}")
def delete_team(team_id: str, user: dict = Depends(current_user)) -> Dict[str, Any]:
    return service.delete_team(team_or_404(team_id, user), user)


@router.get("/{team_id}/members")
def team_members(team_id: str, user: dict = Depends(current_user)) -> Dict[str, Any]:
    """Your role on this team, and (for the owner) who it is shared with."""
    team, role = access.require(team_id, user, "viewer")
    out: Dict[str, Any] = {"role": role, "roles": list(access.MEMBER_ROLES)}
    if role == "owner":
        out["members"] = repository.list_members(team_id)
    else:
        owner = accounts.get_user(team.get("user_id") or "") or {}
        out["owner"] = owner.get("username", "")
    return out


@router.put("/{team_id}/members/{username}")
def share_team(team_id: str, username: str, body: MemberIn,
               user: dict = Depends(current_user)) -> Dict[str, Any]:
    """Share the team with another account as a viewer or operator."""
    team = team_or_404(team_id, user)
    if body.role not in access.MEMBER_ROLES:
        raise HTTPException(400, "Role must be one of: "
                                 + ", ".join(access.MEMBER_ROLES))
    target = accounts.find_user(username.strip())
    if not target:
        raise HTTPException(404, "No account with that name.")
    if target["id"] == user["id"]:
        raise HTTPException(400, "You already own this team.")
    repository.add_member(team_id, target["id"], body.role, user["id"])
    audit.record(user, "team.share", team_id=team_id, target=target["username"],
                 detail=f"role={body.role}", status=200)
    return {"members": repository.list_members(team_id)}


@router.delete("/{team_id}/members/{username}")
def unshare_team(team_id: str, username: str,
                 user: dict = Depends(current_user)) -> Dict[str, Any]:
    """The owner can remove anyone; a member can remove themselves."""
    team, role = access.require(team_id, user, "viewer")
    if role != "owner" and username.strip() != user["username"]:
        raise HTTPException(403, "Only the owner can remove other people.")
    target = accounts.find_user(username.strip())
    if not target or not repository.remove_member(team_id, target["id"]):
        raise HTTPException(404, "That person does not have access.")
    audit.record(user, "team.unshare", team_id=team_id, target=target["username"],
                 status=200)
    return {"removed": target["username"]}


@router.patch("/{team_id}/active")
def set_team_active(team_id: str, body: ActiveIn,
                    user: dict = Depends(current_user)) -> Dict[str, Any]:
    """Switch a team off (kept, but it will not run: no manual runs, no
    schedule, no webhook) or back on."""
    team_or_404(team_id, user)
    repository.set_active(team_id, body.active)
    return {"ok": True, "active": body.active}


@router.post("/{team_id}/clone")
def clone_team(team_id: str, body: CloneTeamIn,
               user: dict = Depends(current_user)) -> Dict[str, Any]:
    """Create a new team with the same setup under a new name. The copy
    starts empty: no knowledge, memory, files or run history, and its
    schedule is off so the two do not both fire."""
    team = team_or_404(team_id, user)
    name = (body.name or "").strip()
    if not name:
        raise HTTPException(400, "Give the copy a name.")
    if repository.name_taken(user["id"], name):
        raise HTTPException(409, "You already have a team with that name.")
    spec = TeamSpec.model_validate(team["spec"])
    spec.team_name = name
    spec.schedule.enabled = False
    result = service.create_team(spec, f"clone-{team_id}", user)
    if result.get("created"):
        result["cloned_from"] = team_id
    return result


@router.patch("/{team_id}/schedule")
def set_schedule(team_id: str, body: Schedule,
                 user: dict = Depends(current_user)) -> Dict[str, Any]:
    team = team_or_404(team_id, user)
    spec = TeamSpec.model_validate(team["spec"])
    spec.schedule = body
    repository.update_team_spec(team_id, spec.model_dump(by_alias=True))
    return {"ok": True, "schedule": spec.schedule.model_dump()}


class ApprovalsIn(BaseModel):
    agents: List[str] = []


@router.get("/{team_id}/approvals")
def get_approvals(team_id: str, user: dict = Depends(current_user)) -> Dict[str, Any]:
    team = team_or_404(team_id, user)
    return {"agents": repository.approval_agents(team),
            "timeout_s": approvals.timeout_s()}


@router.patch("/{team_id}/approvals")
def set_approvals(team_id: str, body: ApprovalsIn,
                  user: dict = Depends(current_user)) -> Dict[str, Any]:
    """Choose which agents pause for the owner's decision before running.
    Only agents that exist in the team can be gated."""
    team = team_or_404(team_id, user)
    spec = TeamSpec.model_validate(team["spec"])
    known = {a.name for a in spec.sub_agents}
    unknown = [n for n in body.agents if n not in known]
    if unknown:
        raise HTTPException(400, "Unknown agent: " + ", ".join(unknown))
    names = sorted(set(body.agents))
    repository.set_approval_agents(team_id, names)
    return {"agents": names}
