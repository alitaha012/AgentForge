"""The build chat: start a session, send messages, read and confirm the team spec."""
from __future__ import annotations

import hashlib
import json
import logging
import threading
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException

from ...container import ARCHITECT, RUNTIME
from ...core.errors import runtime_hint
from ...security import trust
from ..auth import repository as accounts
from ..auth.dependencies import current_user
from ..awareness import context as awareness
from ..teams import service as teams_service
from ..teams.schema import TeamSpec
from ..workspace import jail, uploads
from . import repository
from .models import ChatIn, ConfirmIn

router = APIRouter(tags=["interview"])
log = logging.getLogger("agentforge.interview")

# Writing the team spec is the slow turn (about a minute at high reasoning).
# The moment every question is answered the person is about to say "go", so
# the design is started then, in the background, for exactly that wording; if
# the next message is a "go" on an unchanged conversation it is already done.
_GO_TEXT = "Yes, go ahead and build it."
_PRE: Dict[str, Dict[str, Any]] = {}
_PRE_LOCK = threading.Lock()
_TRIED: set = set()      # one speculative design per conversation at a time
_POOL = ThreadPoolExecutor(max_workers=2, thread_name_prefix="design-ahead")


def _key(history) -> str:
    raw = json.dumps([(m.get("role"), m.get("content")) for m in history],
                     ensure_ascii=False)
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()


def _said_go(message: str) -> bool:
    from .architect import _SAID_GO
    said = (message or "").strip().lower()
    return len(said) <= 60 and bool(_SAID_GO.match(said))


def _run_turn(history, message, owner, staged, allowed, context, voice,
              force_design=False):
    out = ARCHITECT.turn(history, message, owner, files=staged,
                         allowed=allowed, context=context, voice=voice,
                         force_design=force_design)
    text, spec, issues, new_history, progress = out
    if spec and any(i.level == "error" for i in issues):
        out = ARCHITECT.repair(new_history, issues, owner)
    return out


def _design_ahead(sid, saved_history, owner, staged, allowed, context, voice):
    key = _key(saved_history)
    with _PRE_LOCK:
        if sid in _TRIED:
            return
        _TRIED.add(sid)
        _PRE[sid] = {"key": key, "future": _POOL.submit(
            _run_turn, saved_history, _GO_TEXT, owner, staged, allowed,
            context, voice, True)}
    log.info("designing ahead for session %s", sid[:8])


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
    context = awareness.section(body.awareness)
    staged = uploads.describe(jail.staging_dir(owner, body.session_id))
    out = None
    with _PRE_LOCK:
        pre = _PRE.pop(body.session_id, None)
    if pre and pre["key"] == _key(history) and _said_go(body.message):
        try:
            out = pre["future"].result(timeout=300)
            out[3][-2]["content"] = body.message   # keep what was really said
            log.info("design was ready ahead of time")
        except Exception as e:
            log.warning("design-ahead failed (%s); designing now", e)
            out = None
    try:
        if out is None:
            out = _run_turn(history, body.message, owner, staged, allowed,
                            context, body.voice)
        text, spec, issues, history, progress = out
    except Exception as e:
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
        with _PRE_LOCK:
            _TRIED.discard(body.session_id)
    if not spec and (progress or {}).get("ready"):
        _design_ahead(body.session_id, history, owner, staged, allowed,
                      context, body.voice)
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
    _own_session(session_id, user)
    raw = body.spec or (repository.latest_spec(session_id) or {}).get("spec")
    if not raw:
        raise HTTPException(404, "no spec to confirm")
    try:
        spec = TeamSpec.model_validate(raw)
    except Exception as e:
        raise HTTPException(422, f"spec invalid: {e}")
    return teams_service.create_team(spec, session_id, user)
