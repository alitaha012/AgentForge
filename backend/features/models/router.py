"""Which model each agent runs on, the price list and a team's model policy."""
from __future__ import annotations

from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from .. import audit
from ..auth.dependencies import current_admin, current_user
from ..teams import access
from ..teams import repository as teams_repo
from ..teams.schema import TeamSpec
from . import catalogue, routing

router = APIRouter(tags=["models"])


class ModelIn(BaseModel):
    provider: str = ""
    model: str = Field(min_length=1, max_length=120)
    label: Optional[str] = Field(default=None, max_length=80)
    price_in: Optional[float] = Field(default=None, ge=0, le=10_000)
    price_out: Optional[float] = Field(default=None, ge=0, le=10_000)
    quality: Optional[int] = Field(default=None, ge=1, le=5)
    enabled: Optional[bool] = None


class PolicyIn(BaseModel):
    policy: str


@router.get("/api/models")
def list_models(user: dict = Depends(current_user)) -> Dict[str, Any]:
    return {"models": catalogue.entries(), "policies": list(routing.POLICIES)}


@router.put("/api/models")
def save_model(body: ModelIn,
               user: dict = Depends(current_admin)) -> Dict[str, Any]:
    fields = body.model_dump(exclude_unset=True)
    for k in ("provider", "model"):
        fields.pop(k, None)
    if "enabled" in fields:
        fields["enabled"] = None if fields["enabled"] is None else int(fields["enabled"])
    entry = catalogue.save(body.provider.strip(), body.model.strip(), **fields)
    audit.record(user, "model.save", target=body.model, detail=",".join(sorted(fields)))
    return {"model": entry}


@router.delete("/api/models")
def reset_model(provider: str = Query(""), model: str = Query(...),
                user: dict = Depends(current_admin)) -> Dict[str, Any]:
    if not catalogue.reset(provider, model):
        raise HTTPException(404, "There are no changes to undo for that model.")
    audit.record(user, "model.reset", target=model)
    return {"ok": True}


@router.get("/api/teams/{team_id}/models")
def team_models(team_id: str,
                user: dict = Depends(current_user)) -> Dict[str, Any]:
    team, _role = access.require(team_id, user, "viewer")
    return routing.plan(TeamSpec.model_validate(team["spec"]))


@router.put("/api/teams/{team_id}/models")
def set_team_policy(team_id: str, body: PolicyIn,
                    user: dict = Depends(current_user)) -> Dict[str, Any]:
    team, _role = access.require(team_id, user, "owner")
    if body.policy not in routing.POLICIES:
        raise HTTPException(422, "policy must be one of: "
                                 + ", ".join(routing.POLICIES))
    spec = TeamSpec.model_validate(team["spec"])
    spec.main_agent.model_policy = body.policy
    teams_repo.update_team_spec(team_id, spec.model_dump(by_alias=True))
    audit.record(user, "team.model_policy", team_id=team_id, target=body.policy)
    return routing.plan(spec)
