"""Connect, pair and switch a team's Telegram bot."""
from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from ..auth.dependencies import current_user
from ..teams.router import team_or_404
from . import builder_bot, telegram

router = APIRouter(prefix="/api/teams/{team_id}/telegram", tags=["channels"])


class TokenIn(BaseModel):
    token: str = ""


@router.get("")
def status(team_id: str, user: dict = Depends(current_user)) -> Dict[str, Any]:
    team_or_404(team_id, user)
    return telegram.info(team_id)


@router.put("")
def connect(team_id: str, body: TokenIn, user: dict = Depends(current_user)) -> Dict[str, Any]:
    team_or_404(team_id, user)
    token = (body.token or "").strip()
    try:
        bot = telegram.verify_token(token)
    except telegram.TelegramError as e:
        raise HTTPException(400, str(e))
    if telegram.token_in_use(token, team_id):
        raise HTTPException(409, "That bot is already connected to another team.")
    telegram.save_token(team_id, token, bot)
    return telegram.info(team_id)


@router.post("/pair")
def pair(team_id: str, user: dict = Depends(current_user)) -> Dict[str, Any]:
    team_or_404(team_id, user)
    link = telegram.get(team_id)
    if not link:
        raise HTTPException(400, "Connect a bot first.")
    code = telegram.new_pair_code(team_id)
    return {"code": code, "bot": link.get("bot") or "",
            "expires_in": telegram.PAIR_TTL_S}


@router.delete("/chats/{chat_id}")
def unlink(team_id: str, chat_id: int, user: dict = Depends(current_user)) -> Dict[str, Any]:
    team_or_404(team_id, user)
    if not telegram.unlink_chat(team_id, chat_id):
        raise HTTPException(404, "No such chat.")
    return telegram.info(team_id)


@router.post("/enable")
def enable(team_id: str, user: dict = Depends(current_user)) -> Dict[str, Any]:
    team_or_404(team_id, user)
    if not telegram.get(team_id):
        raise HTTPException(400, "Connect a bot first.")
    telegram.set_enabled(team_id, True)
    return telegram.info(team_id)


@router.post("/disable")
def disable(team_id: str, user: dict = Depends(current_user)) -> Dict[str, Any]:
    team_or_404(team_id, user)
    if telegram.get(team_id):
        telegram.set_enabled(team_id, False)
    return telegram.info(team_id)


@router.delete("")
def disconnect(team_id: str, user: dict = Depends(current_user)) -> Dict[str, Any]:
    team_or_404(team_id, user)
    telegram.remove(team_id)
    return telegram.info(team_id)


@router.post("/create-bot")
def create_bot(team_id: str, user: dict = Depends(current_user)) -> Dict[str, Any]:
    """Offer to create this team's own Telegram bot through the account's
    builder bot (Telegram's managed bots). Returns what the page should show:
    state is no-bot, no-chat, needs-mode, already or ready (with the link)."""
    team = team_or_404(team_id, user)
    link = telegram.get(team_id)
    if link:
        return {"state": "already", "bot": link.get("bot") or ""}
    return builder_bot.offer_for_team(user, team_id, team.get("name") or "Team")
