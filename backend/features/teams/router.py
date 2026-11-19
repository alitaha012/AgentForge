from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException

from ..auth.dependencies import current_user
from . import repository, service

router = APIRouter(prefix="/api/teams", tags=["teams"])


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
    return team_or_404(team_id, user)


@router.delete("/{team_id}")
def delete_team(team_id: str, user: dict = Depends(current_user)) -> Dict[str, Any]:
    return service.delete_team(team_or_404(team_id, user), user)
