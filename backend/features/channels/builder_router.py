from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from ..auth.dependencies import current_user
from . import builder_bot as bb
from . import telegram

router = APIRouter(prefix="/api/builder-bot", tags=["channels"])


class TokenIn(BaseModel):
    token: str = ""


def _taken(token: str, user_id: str) -> bool:
    # A bot can only be read by one poller; a team's bot or another account's
    # builder bot would fight over its messages.
    return bb.token_in_use(token, user_id) or telegram.token_in_use(token)


@router.get("")
def status(user: dict = Depends(current_user)) -> Dict[str, Any]:
    return bb.info(user["id"])


@router.put("")
def connect(body: TokenIn, user: dict = Depends(current_user)) -> Dict[str, Any]:
    token = (body.token or "").strip()
    try:
        bot = telegram.verify_token(token)
    except telegram.TelegramError as e:
        raise HTTPException(400, str(e))
    if _taken(token, user["id"]):
        raise HTTPException(409, "That bot is already connected to a team or another account.")
    bb.save_token(user["id"], token, bot)
    return bb.info(user["id"])


@router.post("/pair")
def pair(user: dict = Depends(current_user)) -> Dict[str, Any]:
    link = bb.get(user["id"])
    if not link:
        raise HTTPException(400, "Connect a bot first.")
    return {"code": bb.new_pair_code(user["id"]), "bot": link.get("bot") or "",
            "expires_in": bb.PAIR_TTL_S}


@router.delete("/chats/{chat_id}")
def unlink(chat_id: int, user: dict = Depends(current_user)) -> Dict[str, Any]:
    if not bb.unlink_chat(user["id"], chat_id):
        raise HTTPException(404, "No such chat.")
    return bb.info(user["id"])


@router.post("/enable")
def enable(user: dict = Depends(current_user)) -> Dict[str, Any]:
    if not bb.get(user["id"]):
        raise HTTPException(400, "Connect a bot first.")
    bb.set_enabled(user["id"], True)
    return bb.info(user["id"])


@router.post("/disable")
def disable(user: dict = Depends(current_user)) -> Dict[str, Any]:
    if bb.get(user["id"]):
        bb.set_enabled(user["id"], False)
    return bb.info(user["id"])


@router.delete("")
def disconnect(user: dict = Depends(current_user)) -> Dict[str, Any]:
    bb.remove(user["id"])
    return bb.info(user["id"])
