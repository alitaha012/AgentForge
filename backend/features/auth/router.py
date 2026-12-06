"""Sign up, sign in, sign out, password change and the list of your sessions."""
from __future__ import annotations

from typing import Any, Dict, Optional

from fastapi import APIRouter, Cookie, Depends, HTTPException, Request, Response

from ...security import ratelimit
from .. import audit
from . import repository, service
from .dependencies import (clear_session_cookie, client_ip, current_user,
                           set_session_cookie)
from .models import ChangePwIn, CredsIn

router = APIRouter(prefix="/api/auth", tags=["auth"])


def _buckets(username: str, request: Request) -> tuple:
    return (f"user:{(username or '').strip().lower()}",
            f"ip:{client_ip(request)}")


def _guard(username: str, request: Request) -> None:
    for bucket in _buckets(username, request):
        wait = ratelimit.locked_for(bucket)
        if wait > 0:
            secs = int(wait) + 1
            when = (f"{secs} seconds" if secs < 90
                    else f"{round(secs / 60)} minutes")
            raise HTTPException(
                429, f"Too many sign-in attempts. Try again in {when}.",
                headers={"Retry-After": str(secs)})


def _warm_profiles(username: str) -> None:
    """Prepare the user's agent profiles while they are still reading the page."""
    try:
        from ...runtimes import profiles
        profiles.warm(username.strip())
    except Exception:
        pass


@router.post("/signup")
def signup(body: CredsIn, response: Response, request: Request) -> Dict[str, Any]:
    _guard(body.username, request)
    uid, err = service.sign_up(body.username, body.password)
    if err:
        audit.record({"username": body.username.strip()[:64]}, "auth.signup_failed",
                     detail=err, status=400, ip=client_ip(request))
        ratelimit.note_failure(f"ip:{client_ip(request)}", "address")
        raise HTTPException(400, err)
    token, err = service.log_in(
        body.username, body.password,
        agent=request.headers.get("user-agent", ""), ip=client_ip(request))
    if err or not token:
        raise HTTPException(400, err or "Could not sign in.")
    set_session_cookie(response, token)
    audit.record({"id": uid or "", "username": body.username.strip()}, "auth.signup",
                 status=200, ip=client_ip(request))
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
        audit.record({"username": body.username.strip()[:64]}, "auth.login_failed",
                     status=401, ip=client_ip(request))
        raise HTTPException(401, err or "Could not sign in.")
    ratelimit.clear(*_buckets(body.username, request))
    set_session_cookie(response, token)
    _warm_profiles(body.username)
    _who = repository.find_user(body.username.strip()) or {}
    audit.record({"id": _who.get("id", ""), "username": body.username.strip()},
                 "auth.login", status=200, ip=client_ip(request))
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
    if user:
        _warm_profiles(user["username"])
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
    return {"sessions": repository.list_auth_sessions(user["id"])}


@router.post("/sessions/revoke")
def revoke(agentforge_session: Optional[str] = Cookie(default=None),
           user: dict = Depends(current_user)) -> Dict[str, Any]:
    gone = repository.revoke_other_sessions(
        user["id"], service.token_hash(agentforge_session or ""))
    return {"revoked": gone}
