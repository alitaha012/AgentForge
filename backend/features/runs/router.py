"""Starting a run, resuming one, and reading its trace."""
from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from ..auth.dependencies import current_user
from ..teams import repository as teams_repo
from ..teams.schema import TeamSpec
from . import repository, service

router = APIRouter(tags=["runs"])


class RunIn(BaseModel):
    message: str


@router.post("/api/teams/{team_id}/run")
def run_team(team_id: str, body: RunIn,
             user: dict = Depends(current_user)) -> StreamingResponse:
    team = teams_repo.get_team(team_id, user["id"])
    if not team:
        raise HTTPException(404, "unknown team")
    spec = TeamSpec.model_validate(team["spec"])
    run_id = repository.start_run(team_id, body.message, user["id"])
    return service.stream_run(spec, body.message, user, run_id, team["name"])


@router.post("/api/runs/{run_id}/resume")
def resume_run(run_id: str,
               user: dict = Depends(current_user)) -> StreamingResponse:
    """Retry a run, keeping whatever already succeeded.

    A run that died on one agent's timeout threw away every result before it.
    The finished steps are copied into the new run, so the agents that
    already answered are not asked again — only the work that never
    completed is.
    """
    old = repository.get_run(run_id, user["id"])
    if not old:
        raise HTTPException(404, "unknown run")
    team = teams_repo.get_team(old["team_id"], user["id"])
    if not team:
        raise HTTPException(404, "unknown team")
    spec = TeamSpec.model_validate(team["spec"])
    new_id = repository.start_run(old["team_id"], old["message"], user["id"])
    reused = repository.copy_steps(run_id, new_id)
    return service.stream_run(
        spec, old["message"], user, new_id, team["name"],
        note=f"resumed from {run_id}: {reused} finished step(s) carried over")


@router.get("/api/runs/{run_id}/trace")
def trace(run_id: str, user: dict = Depends(current_user)) -> Dict[str, Any]:
    if repository.run_owner(run_id) != user["id"]:
        raise HTTPException(404, "No such run.")
    return {"run_id": run_id, "trace": repository.get_trace(run_id)}
