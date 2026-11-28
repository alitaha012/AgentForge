from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException

from ..auth.dependencies import current_user
from ..teams.router import team_or_404
from . import livekit

router = APIRouter(prefix="/api/teams/{team_id}/livekit", tags=["channels"])


@router.get("")
def status(team_id: str, user: dict = Depends(current_user)) -> Dict[str, Any]:
    team_or_404(team_id, user)
    cfg = livekit.config()
    return {"configured": bool(cfg), "url": cfg["url"] if cfg else ""}


@router.post("/token")
def token(team_id: str, user: dict = Depends(current_user)) -> Dict[str, Any]:
    """A short-lived join token for a fresh room made for this team. The
    voice worker answers in that room; the owner's browser or the LiveKit
    playground joins with this token."""
    team = team_or_404(team_id, user)
    cfg = livekit.config()
    if not cfg:
        raise HTTPException(503, "LiveKit is not set up on this server. Set "
                                 "LIVEKIT_URL, LIVEKIT_API_KEY and LIVEKIT_API_SECRET.")
    room = livekit.room_name(team["id"])
    identity = livekit.identity_of(user["id"])
    jwt = livekit.mint(cfg["key"], cfg["secret"], identity, room,
                       name=user.get("username") or identity)
    return {"url": cfg["url"], "room": room, "token": jwt, "identity": identity,
            "expires_in": livekit.TOKEN_TTL_S}
