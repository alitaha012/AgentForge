"""Signing up, signing in, and the sessions that result."""
from __future__ import annotations

from typing import Any, Dict, Optional

from fastapi import APIRouter, Cookie, Depends, HTTPException, Request, Response

from ...security import ratelimit
from . import repository, service
from .dependencies import (clear_session_cookie, client_ip, current_user,
                           set_session_cookie)
from .models import ChangePwIn, CredsIn

router = APIRouter(prefix="/api/auth", tags=["auth"])


def _buckets(username: str, request: Request) -> tuple:
    """The two limits a sign-in attempt counts against."""
    return (f"user:{(username or '').strip().lower()}",
            f"ip:{client_ip(request)}")


def _guard(username: str, request: Request) -> None:
    for bucket in _buckets(username, request):
        wait = ratelimit.locked_for(bucket)
        if wait > 0:
            secs = int(wait) + 1
            when = (f"{secs} seconds" if secs < 90
                    else f"{round(secs / 60)} minutes")
            # 429, and the same wording whichever bucket tripped: saying
            # "this account is locked" would confirm the account exists.
            raise HTTPException(
                429, f"Too many sign-in attempts. Try again in {when}.",
                headers={"Retry-After": str(secs)})


@router.post("/signup")
def signup(body: CredsIn, response: Response, request: Request) -> Dict[str, Any]:
    _guard(body.username, request)
    uid, err = service.sign_up(body.username, body.password)
    if err:
        # A rejected signup is also a probe for which names are taken.
        ratelimit.note_failure(f"ip:{client_ip(request)}", "address")
        raise HTTPException(400, err)
    token, err = service.log_in(
        body.username, body.password,
        agent=request.headers.get("user-agent", ""), ip=client_ip(request))
    if err or not token:
        raise HTTPException(400, err or "Could not sign in.")
    set_session_cookie(response, token)
    return {"username": body.username.strip()}


@router.post("/login")
def login(body: CredsIn, response: Response, request: Request) -> Dict[str, Any]:
    _guard(body.username, request)
    token, err = service.log_in(
        body.username, body.password,
        agent=request.headers.get("user-agent", ""), ip=client_ip(request))
    if err or not token:
        for bucket, kind in zip(_buckets(body.username, request),
                                ("username", "address")):
            ratelimit.note_failure(bucket, kind)
        raise HTTPException(401, err or "Could not sign in.")
    # A correct password forgives what came before it.
    ratelimit.clear(*_buckets(body.username, request))
    set_session_cookie(response, token)
    return {"username": body.username.strip()}


@router.post("/logout")
def logout(response: Response,
           agentforge_session: Optional[str] = Cookie(default=None)) -> Dict[str, bool]:
    service.log_out(agentforge_session or "")
    clear_session_cookie(response)
    return {"ok": True}


@router.get("/me")
def me(agentforge_session: Optional[str] = Cookie(default=None)) -> Dict[str, Any]:
    user = service.user_for_token(agentforge_session or "")
    return {
        "signed_in": bool(user),
        "username": user["username"] if user else None,
        "any_accounts": repository.user_count() > 0,
    }


@router.post("/password")
def change_password(body: ChangePwIn, response: Response,
                    user: dict = Depends(current_user)) -> Dict[str, bool]:
    err = service.change_password(user["id"], body.current_password,
                                  body.new_password)
    if err:
        raise HTTPException(400, err)
    clear_session_cookie(response)
    return {"ok": True}


@router.get("/sessions")
def sessions(user: dict = Depends(current_user)) -> Dict[str, Any]:
    """Where this account is signed in. Never the tokens, only their shape."""
    return {"sessions": repository.list_auth_sessions(user["id"])}


@router.post("/sessions/revoke")
def revoke(agentforge_session: Optional[str] = Cookie(default=None),
           user: dict = Depends(current_user)) -> Dict[str, Any]:
    """Sign out everywhere except here.

    The session making the request is kept: signing the person out of the
    browser they are using to secure the account is not what they asked for.
    """
    gone = repository.revoke_other_sessions(
        user["id"], service.token_hash(agentforge_session or ""))
    return {"revoked": gone}
