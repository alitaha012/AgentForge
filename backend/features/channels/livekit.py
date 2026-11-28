"""Joining a LiveKit room as a person to talk to a team.

AgentForge does not run LiveKit; it only needs to hand a signed join token to
a browser or app, the way LiveKit's own SDKs do. The token is a standard
HS256 JWT, built here so the server needs no extra package. The voice worker
(scripts/livekit_worker.py) is the other half: it joins the same room, turns
speech into text, asks the team, and speaks the answer.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import time
from typing import Any, Dict, Optional

ROOM_PREFIX = "agentforge-"
TOKEN_TTL_S = 15 * 60
OWNER_PREFIX = "user-"


def identity_of(user_id: str) -> str:
    """The name a signed-in person joins a room under. The voice worker
    answers only a participant with this kind of name, which is how LiveKit
    rooms stay owner-only without a voiceprint (each person's microphone is
    already a separate, logged-in track there)."""
    return f"{OWNER_PREFIX}{user_id[:12]}"


def config() -> Optional[Dict[str, str]]:
    url = os.getenv("LIVEKIT_URL", "").strip()
    key = os.getenv("LIVEKIT_API_KEY", "").strip()
    secret = os.getenv("LIVEKIT_API_SECRET", "").strip()
    if not (url and key and secret):
        return None
    return {"url": url, "key": key, "secret": secret}


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def room_name(team_id: str) -> str:
    return f"{ROOM_PREFIX}{team_id}-{secrets.token_hex(3)}"


def team_of_room(room: str) -> str:
    """The team id a room was made for, or "" for a room that is not ours."""
    if not room.startswith(ROOM_PREFIX):
        return ""
    body = room[len(ROOM_PREFIX):]
    return body.rsplit("-", 1)[0] if "-" in body else ""


def mint(key: str, secret: str, identity: str, room: str, name: str = "",
         ttl: int = TOKEN_TTL_S, now: Optional[int] = None) -> str:
    now = int(time.time()) if now is None else now
    claims: Dict[str, Any] = {
        "iss": key, "sub": identity, "name": name or identity,
        "nbf": now, "exp": now + ttl,
        "video": {"room": room, "roomJoin": True, "canPublish": True,
                  "canSubscribe": True, "canPublishData": True},
    }
    head = {"alg": "HS256", "typ": "JWT"}
    signing = (_b64(json.dumps(head, separators=(",", ":")).encode()) + "."
               + _b64(json.dumps(claims, separators=(",", ":")).encode()))
    sig = hmac.new(secret.encode(), signing.encode(), hashlib.sha256).digest()
    return signing + "." + _b64(sig)
