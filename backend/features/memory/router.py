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


# -- memory that is not tied to one team ---------------------------------
#
# Personal memory belongs to the signed-in person and follows them into every
# team. Project memory belongs to one of the owner's projects and is shared by
# the teams in it. Only the person it belongs to can read or change it.

from . import scopes  # noqa: E402


def _scope_args(scope: str, user: dict, name: str = "") -> tuple:
    if scope == "user":
        return "user", user["id"], ""
    key = scopes.project_name(name)
    known = {p["name"].lower() for p in scopes.projects(user["id"])}
    if not key or key.lower() not in known:
        raise HTTPException(404, "No such project. Put a team in it first.")
    return "project", user["id"], key


def _view(scope: str, owner: str, key: str, user: dict) -> Dict[str, Any]:
    out = {"notes": scopes.list_notes(scope, owner, key),
           "max_notes": repository.MAX_NOTES, "max_len": repository.MAX_LEN}
    out["enabled"] = scopes.user_enabled(user["id"]) if scope == "user" else True
    if scope == "project":
        out["project"] = key
    return out


@router.get("/api/projects")
def list_projects(user: dict = Depends(current_user)) -> Dict[str, Any]:
    return {"projects": scopes.projects(user["id"])}


@router.get("/api/memory/user")
def get_user_memory(user: dict = Depends(current_user)) -> Dict[str, Any]:
    return _view("user", user["id"], "", user)


@router.put("/api/memory/user/settings")
def put_user_settings(body: SettingsIn,
                      user: dict = Depends(current_user)) -> Dict[str, Any]:
    scopes.set_user_enabled(user["id"], body.enabled)
    return {"ok": True, "enabled": body.enabled}


@router.post("/api/memory/user")
def add_user_note(body: NoteIn,
                  user: dict = Depends(current_user)) -> Dict[str, Any]:
    note = scopes.add("user", user["id"], "", body.text, "user")
    if not note:
        raise HTTPException(400, "Write something new to remember.")
    return {"note": note}


@router.patch("/api/memory/user/{note_id}")
def edit_user_note(note_id: str, body: NoteIn,
                   user: dict = Depends(current_user)) -> Dict[str, Any]:
    note = scopes.update("user", user["id"], "", note_id, body.text)
    if not note:
        raise HTTPException(404, "No such note.")
    return {"note": note}


@router.delete("/api/memory/user/{note_id}")
def delete_user_note(note_id: str,
                     user: dict = Depends(current_user)) -> Dict[str, Any]:
    if not scopes.delete("user", user["id"], "", note_id):
        raise HTTPException(404, "No such note.")
    return {"ok": True}


@router.delete("/api/memory/user")
def clear_user_notes(user: dict = Depends(current_user)) -> Dict[str, Any]:
    return {"ok": True, "removed": scopes.clear("user", user["id"])}


@router.get("/api/projects/{name}/memory")
def get_project_memory(name: str,
                       user: dict = Depends(current_user)) -> Dict[str, Any]:
    s, o, k = _scope_args("project", user, name)
    return _view(s, o, k, user)


@router.post("/api/projects/{name}/memory")
def add_project_note(name: str, body: NoteIn,
                     user: dict = Depends(current_user)) -> Dict[str, Any]:
    s, o, k = _scope_args("project", user, name)
    note = scopes.add(s, o, k, body.text, "user")
    if not note:
        raise HTTPException(400, "Write something new to remember.")
    return {"note": note}


@router.patch("/api/projects/{name}/memory/{note_id}")
def edit_project_note(name: str, note_id: str, body: NoteIn,
                      user: dict = Depends(current_user)) -> Dict[str, Any]:
    s, o, k = _scope_args("project", user, name)
    note = scopes.update(s, o, k, note_id, body.text)
    if not note:
        raise HTTPException(404, "No such note.")
    return {"note": note}


@router.delete("/api/projects/{name}/memory/{note_id}")
def delete_project_note(name: str, note_id: str,
                        user: dict = Depends(current_user)) -> Dict[str, Any]:
    s, o, k = _scope_args("project", user, name)
    if not scopes.delete(s, o, k, note_id):
        raise HTTPException(404, "No such note.")
    return {"ok": True}


@router.delete("/api/projects/{name}/memory")
def clear_project_notes(name: str,
                        user: dict = Depends(current_user)) -> Dict[str, Any]:
    s, o, k = _scope_args("project", user, name)
    return {"ok": True, "removed": scopes.clear(s, o, k)}
