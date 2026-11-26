from __future__ import annotations

import json
from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel

from ...security import ratelimit
from ..auth.dependencies import current_user
from ..teams.router import team_or_404
from . import whatsapp

router = APIRouter(tags=["channels"])
MAX_BODY = 1_000_000


class ConnectIn(BaseModel):
    phone_id: str = ""
    token: str = ""
    app_secret: str = ""


def _info(request: Request, team_id: str) -> Dict[str, Any]:
    return whatsapp.info(team_id, str(request.base_url))


# ---- Meta calls these two: no session, protected by verify token / signature ----

@router.get("/api/whatsapp/{team_id}/webhook", response_class=PlainTextResponse)
def handshake(team_id: str,
              mode: str = Query("", alias="hub.mode"),
              token: str = Query("", alias="hub.verify_token"),
              challenge: str = Query("", alias="hub.challenge")) -> str:
    if not whatsapp.check_subscription(whatsapp.get(team_id), mode, token):
        raise HTTPException(403, "Verification failed.")
    return challenge


@router.post("/api/whatsapp/{team_id}/webhook")
async def receive(team_id: str, request: Request) -> Dict[str, Any]:
    link = whatsapp.get(team_id)
    bucket = f"whatsapp-sig:{team_id}"
    if not link or ratelimit.locked_for(bucket):
        raise HTTPException(404, "Not found.")
    raw = await request.body()
    if len(raw) > MAX_BODY:
        raise HTTPException(413, "Too large.")
    if not whatsapp.signature_ok(link, raw, request.headers.get("x-hub-signature-256", "")):
        ratelimit.note_failure(bucket, "whatsapp")
        raise HTTPException(403, "Bad signature.")
    try:
        payload = json.loads(raw.decode("utf-8"))
    except ValueError:
        raise HTTPException(400, "Not JSON.")
    import threading
    threading.Thread(target=whatsapp.process, args=(team_id, payload), daemon=True,
                     name=f"agentforge-wa-in-{team_id}").start()
    return {"ok": True}


# ---- the owner's side -------------------------------------------------------

mgmt = APIRouter(prefix="/api/teams/{team_id}/whatsapp", tags=["channels"])


@mgmt.get("")
def status(team_id: str, request: Request, user: dict = Depends(current_user)) -> Dict[str, Any]:
    team_or_404(team_id, user)
    return _info(request, team_id)


@mgmt.put("")
def connect(team_id: str, body: ConnectIn, request: Request,
            user: dict = Depends(current_user)) -> Dict[str, Any]:
    team_or_404(team_id, user)
    phone_id, token, secret = body.phone_id.strip(), body.token.strip(), body.app_secret.strip()
    try:
        display = whatsapp.verify_credentials(phone_id, token, secret)
    except whatsapp.WhatsAppError as e:
        raise HTTPException(400, str(e))
    if whatsapp.phone_in_use(phone_id, team_id):
        raise HTTPException(409, "That number is already connected to another team.")
    whatsapp.save(team_id, phone_id, token, secret, display)
    return _info(request, team_id)


@mgmt.post("/pair")
def pair(team_id: str, user: dict = Depends(current_user)) -> Dict[str, Any]:
    team_or_404(team_id, user)
    link = whatsapp.get(team_id)
    if not link:
        raise HTTPException(400, "Connect a number first.")
    return {"code": whatsapp.new_pair_code(team_id), "number": link.get("display") or "",
            "expires_in": whatsapp.PAIR_TTL_S}


@mgmt.delete("/numbers/{number}")
def unlink(team_id: str, number: str, request: Request,
           user: dict = Depends(current_user)) -> Dict[str, Any]:
    team_or_404(team_id, user)
    if not whatsapp.unlink_number(team_id, number):
        raise HTTPException(404, "No such number.")
    return _info(request, team_id)


@mgmt.post("/enable")
def enable(team_id: str, request: Request, user: dict = Depends(current_user)) -> Dict[str, Any]:
    team_or_404(team_id, user)
    if not whatsapp.get(team_id):
        raise HTTPException(400, "Connect a number first.")
    whatsapp.set_enabled(team_id, True)
    return _info(request, team_id)


@mgmt.post("/disable")
def disable(team_id: str, request: Request, user: dict = Depends(current_user)) -> Dict[str, Any]:
    team_or_404(team_id, user)
    if whatsapp.get(team_id):
        whatsapp.set_enabled(team_id, False)
    return _info(request, team_id)


@mgmt.delete("")
def disconnect(team_id: str, request: Request, user: dict = Depends(current_user)) -> Dict[str, Any]:
    team_or_404(team_id, user)
    whatsapp.remove(team_id)
    return _info(request, team_id)
