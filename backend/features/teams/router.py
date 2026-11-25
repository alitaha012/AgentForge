from __future__ import annotations

from typing import Any, Dict, List

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from ..auth.dependencies import current_user
from ..evals.router import router as evals_router
from ..runs import approvals
from . import repository, service
from .schema import Schedule, TeamSpec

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


@router.get("/{team_id}")
def team_detail(team_id: str, user: dict = Depends(current_user)) -> Dict[str, Any]:
    # A hash isn't reversible to the plaintext token, and only the team's
    # own owner can reach this endpoint at all -- but it never needs to
    # leave the server, so strip it rather than rely on that alone.
    team = dict(team_or_404(team_id, user))
    team.pop("webhook_token_hash", None)
    # The delivery signing secret is stored in plaintext (it has to be, to
    # sign), so it must never ride along in any team response.
    team.pop("delivery_secret", None)
    return team


@router.delete("/{team_id}")
def delete_team(team_id: str, user: dict = Depends(current_user)) -> Dict[str, Any]:
    return service.delete_team(team_or_404(team_id, user), user)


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
