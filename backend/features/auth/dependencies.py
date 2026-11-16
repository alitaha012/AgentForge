"""Who is calling, and may they.

Every other feature depends on this module rather than on the auth router,
so "signed in" and "is an admin" are defined once and asked for the same way
everywhere.
"""
from __future__ import annotations

from typing import Optional

from fastapi import Cookie, Depends, HTTPException, Request, Response

from ...config import COOKIE_NAME, COOKIE_SECURE, SESSION_TTL_DAYS, TRUST_PROXY
from . import repository, service


def current_user(agentforge_session: Optional[str] = Cookie(default=None)) -> dict:
    """The signed-in account, or a 401."""
    user = service.user_for_token(agentforge_session or "")
    if not user:
        raise HTTPException(401, "Sign in first.")
    return user


def current_admin(user: dict = Depends(current_user)) -> dict:
    """An admin, or a 404 — the admin area does not announce that it exists."""
    if not repository.is_admin(user["id"]):
        raise HTTPException(404, "Not found.")
    return user


def set_session_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        COOKIE_NAME, token,
        max_age=SESSION_TTL_DAYS * 86400,
        httponly=True,       # JavaScript cannot read it, so XSS cannot steal it
        samesite="lax",      # not sent on cross-site form posts
        secure=COOKIE_SECURE,
        path="/",
    )


def clear_session_cookie(response: Response) -> None:
    response.delete_cookie(COOKIE_NAME, path="/")


def client_ip(request: Request) -> str:
    """The caller's address.

    X-Forwarded-For is only believed when the deployment says it sits behind
    a proxy it trusts. Taking it on faith would let anyone set their own
    bucket by sending a header, which turns the per-address limit into
    decoration.
    """
    if TRUST_PROXY:
        fwd = request.headers.get("x-forwarded-for", "")
        if fwd:
            return fwd.split(",")[0].strip()
    return request.client.host if request.client else "unknown"
