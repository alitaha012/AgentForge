from __future__ import annotations

import json
from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel

from ...security import ratelimit
from ..auth.dependencies import current_user
from ..teams.router import team_or_404
from . import messenger

router = APIRouter(tags=["channels"])
MAX_BODY = 1_000_000


class ConnectIn(BaseModel):
    token: str = ""
    app_secret: str = ""


def _info(request: Request, team_id: str) -> Dict[str, Any]:
    return messenger.info(team_id, str(request.base_url))


# ---- Meta calls these two: no session, protected by verify token / signature ----

@router.get("/api/messenger/{team_id}/webhook", response_class=PlainTextResponse)
def handshake(team_id: str,
              mode: str = Query("", alias="hub.mode"),
              token: str = Query("", alias="hub.verify_token"),
              challenge: str = Query("", alias="hub.challenge")) -> str:
    if not messenger.check_subscription(messenger.get(team_id), mode, token):
        raise HTTPException(403, "Verification failed.")
    return challenge


@router.post("/api/messenger/{team_id}/webhook")
async def receive(team_id: str, request: Request) -> Dict[str, Any]:
    link = messenger.get(team_id)
    bucket = f"messenger-sig:{team_id}"
    if not link or ratelimit.locked_for(bucket):
        raise HTTPException(404, "Not found.")
    raw = await request.body()
    if len(raw) > MAX_BODY:
        raise HTTPException(413, "Too large.")
    if not messenger.signature_ok(link, raw, request.headers.get("x-hub-signature-256", "")):
        ratelimit.note_failure(bucket, "messenger")
        raise HTTPException(403, "Bad signature.")
    try:
        payload = json.loads(raw.decode("utf-8"))
    except ValueError:
        raise HTTPException(400, "Not JSON.")
    import threading
    threading.Thread(target=messenger.process, args=(team_id, payload), daemon=True,
                     name=f"agentforge-ms-in-{team_id}").start()
    return {"ok": True}


# ---- the owner's side -------------------------------------------------------

mgmt = APIRouter(prefix="/api/teams/{team_id}/messenger", tags=["channels"])


@mgmt.get("")
def status(team_id: str, request: Request, user: dict = Depends(current_user)) -> Dict[str, Any]:
    team_or_404(team_id, user)
    return _info(request, team_id)


@mgmt.put("")
def connect(team_id: str, body: ConnectIn, request: Request,
            user: dict = Depends(current_user)) -> Dict[str, Any]:
    team_or_404(team_id, user)
    token, secret = body.token.strip(), body.app_secret.strip()
    try:
        page = messenger.verify_credentials(token, secret)
    except messenger.MessengerError as e:
        raise HTTPException(400, str(e))
    if messenger.page_in_use(page["id"], team_id):
        raise HTTPException(409, "That Page is already connected to another team.")
    messenger.save(team_id, page["id"], token, secret, page["name"])
    return _info(request, team_id)


@mgmt.post("/pair")
def pair(team_id: str, user: dict = Depends(current_user)) -> Dict[str, Any]:
    team_or_404(team_id, user)
    link = messenger.get(team_id)
    if not link:
        raise HTTPException(400, "Connect a Page first.")
    return {"code": messenger.new_pair_code(team_id), "page": link.get("display") or "",
            "expires_in": messenger.PAIR_TTL_S}


@mgmt.delete("/people/{person}")
def unlink(team_id: str, person: str, request: Request,
           user: dict = Depends(current_user)) -> Dict[str, Any]:
    team_or_404(team_id, user)
    if not messenger.unlink_person(team_id, person):
        raise HTTPException(404, "No such person.")
    return _info(request, team_id)


@mgmt.post("/enable")
def enable(team_id: str, request: Request, user: dict = Depends(current_user)) -> Dict[str, Any]:
    team_or_404(team_id, user)
    if not messenger.get(team_id):
        raise HTTPException(400, "Connect a Page first.")
    messenger.set_enabled(team_id, True)
    return _info(request, team_id)


@mgmt.post("/disable")
def disable(team_id: str, request: Request, user: dict = Depends(current_user)) -> Dict[str, Any]:
    team_or_404(team_id, user)
    if messenger.get(team_id):
        messenger.set_enabled(team_id, False)
    return _info(request, team_id)


@mgmt.delete("")
def disconnect(team_id: str, request: Request, user: dict = Depends(current_user)) -> Dict[str, Any]:
    team_or_404(team_id, user)
    messenger.remove(team_id)
    return _info(request, team_id)
