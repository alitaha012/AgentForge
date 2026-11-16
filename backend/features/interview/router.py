"""The conversation that turns a description of work into a team.

Three steps: open a session, talk until a spec is drafted, confirm it. The
build itself belongs to the teams feature; this router hands over once the
person says yes.
"""
from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException

from ...container import ARCHITECT, RUNTIME
from ...core.errors import runtime_hint
from ...security import trust
from ..auth import repository as accounts
from ..auth.dependencies import current_user
from ..teams import service as teams_service
from ..teams.schema import TeamSpec
from ..workspace import jail, uploads
from . import repository
from .models import ChatIn, ConfirmIn

router = APIRouter(tags=["interview"])


def _own_session(sid: str, user: dict) -> None:
    if repository.session_owner(sid) != user["id"]:
        raise HTTPException(404, "No such session.")


@router.post("/api/session")
def new_session(user: dict = Depends(current_user)) -> Dict[str, str]:
    return {"session_id": repository.create_session(user["id"])}


@router.post("/api/chat")
def chat(body: ChatIn, user: dict = Depends(current_user)) -> Dict[str, Any]:
    _own_session(body.session_id, user)
    history = repository.get_messages(body.session_id)
    owner = user["username"]
    allowed = accounts.allowed_toolsets(user["id"]) or trust.default_policy()
    try:
        staged = uploads.describe(jail.staging_dir(owner, body.session_id))
        text, spec, issues, history, progress = ARCHITECT.turn(
            history, body.message, owner, files=staged, allowed=allowed)
        if spec and any(i.level == "error" for i in issues):
            text, spec, issues, history, progress = ARCHITECT.repair(
                history, issues, owner)
    except Exception as e:
        # Hermes itself failed. Hand the real reason to the user instead of a
        # bare 500 whose cause only appears in the server log.
        raise HTTPException(503, runtime_hint(e)) from e

    repository.set_messages(body.session_id, history)

    payload: Dict[str, Any] = {
        "took_ms": getattr(RUNTIME, "last_ms", None),
        "reply": text,
        "issues": [i.model_dump() for i in issues],
        "spec": None,
        "ready": False,
        "progress": progress,
    }
    if spec:
        meta = repository.save_spec(body.session_id,
                                    spec.model_dump(by_alias=True))
        payload["spec"] = spec.model_dump(by_alias=True)
        payload["spec_version"] = meta["version"]
        payload["ready"] = not any(i.level == "error" for i in issues)
    return payload


@router.get("/api/spec/{session_id}")
def get_spec(session_id: str,
             user: dict = Depends(current_user)) -> Dict[str, Any]:
    _own_session(session_id, user)
    latest = repository.latest_spec(session_id)
    if not latest:
        raise HTTPException(404, "no spec drafted in this session yet")
    return latest


@router.post("/api/spec/{session_id}/confirm")
def confirm(session_id: str, body: ConfirmIn,
            user: dict = Depends(current_user)) -> Dict[str, Any]:
    """Yes, build it. From here the teams feature owns what happens."""
    _own_session(session_id, user)
    raw = body.spec or (repository.latest_spec(session_id) or {}).get("spec")
    if not raw:
        raise HTTPException(404, "no spec to confirm")
    try:
        spec = TeamSpec.model_validate(raw)
    except Exception as e:
        raise HTTPException(422, f"spec invalid: {e}")
    return teams_service.create_team(spec, session_id, user)
