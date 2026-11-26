from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from ..auth.dependencies import current_user
from ..teams import repository as teams_repo
from . import repository

router = APIRouter(tags=["memory"])


class NoteIn(BaseModel):
    text: str


class SettingsIn(BaseModel):
    enabled: bool


def _team(team_id: str, user: dict) -> dict:
    team = teams_repo.get_team(team_id, user["id"])
    if not team:
        raise HTTPException(404, "unknown team")
    return team


@router.get("/api/teams/{team_id}/memory")
def get_memory(team_id: str,
               user: dict = Depends(current_user)) -> Dict[str, Any]:
    _team(team_id, user)
    return {"enabled": repository.enabled(team_id),
            "notes": repository.list_notes(team_id),
            "max_notes": repository.MAX_NOTES,
            "max_len": repository.MAX_LEN}


@router.put("/api/teams/{team_id}/memory/settings")
def put_settings(team_id: str, body: SettingsIn,
                 user: dict = Depends(current_user)) -> Dict[str, Any]:
    _team(team_id, user)
    repository.set_enabled(team_id, body.enabled)
    return {"ok": True, "enabled": body.enabled}


@router.post("/api/teams/{team_id}/memory")
def add_note(team_id: str, body: NoteIn,
             user: dict = Depends(current_user)) -> Dict[str, Any]:
    _team(team_id, user)
    note = repository.add(team_id, body.text, source="user")
    if not note:
        raise HTTPException(400, "Write something new to remember.")
    return {"note": note}


@router.patch("/api/teams/{team_id}/memory/{note_id}")
def edit_note(team_id: str, note_id: str, body: NoteIn,
              user: dict = Depends(current_user)) -> Dict[str, Any]:
    _team(team_id, user)
    note = repository.update(team_id, note_id, body.text)
    if not note:
        raise HTTPException(404, "No such note.")
    return {"note": note}


@router.delete("/api/teams/{team_id}/memory/{note_id}")
def delete_note(team_id: str, note_id: str,
                user: dict = Depends(current_user)) -> Dict[str, Any]:
    _team(team_id, user)
    if not repository.delete(team_id, note_id):
        raise HTTPException(404, "No such note.")
    return {"ok": True}


@router.delete("/api/teams/{team_id}/memory")
def clear_notes(team_id: str,
                user: dict = Depends(current_user)) -> Dict[str, Any]:
    _team(team_id, user)
    return {"ok": True, "removed": repository.clear(team_id)}
