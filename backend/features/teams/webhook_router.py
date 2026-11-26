from __future__ import annotations

import hmac
import secrets
import time
from typing import Any, Dict

from fastapi import APIRouter, Depends, Header, HTTPException, Request

from ...security import ratelimit
from ..auth.dependencies import current_user
from ..auth.service import token_hash
from ..runs import delivery, scheduler
from ..runs import repository as runs_repo
from . import repository
from ..channels import dify_tool
from .models import AskIn, DeliveryIn, WebhookMessageIn
from .router import team_or_404

router = APIRouter(prefix="/api/teams/{team_id}/webhook", tags=["webhook"])

# The trigger endpoint below is deliberately NOT behind current_user: the
# whole point is that an outside system (a cron host, Zapier, a plain curl
# in someone's own script) can call it with no AgentForge session at all.
# Its own bearer token is the only credential, which is exactly why every
# other endpoint here (status/rotate/disable/message) stays behind
# current_user and team_or_404 -- those manage the secret, so only the
# team's owner may touch them.


@router.get("")
def webhook_status(team_id: str, user: dict = Depends(current_user)) -> Dict[str, Any]:
    team_or_404(team_id, user)
    return repository.webhook_info(team_id, user["id"])


@router.post("/rotate")
def rotate_webhook(team_id: str, user: dict = Depends(current_user)) -> Dict[str, Any]:
    """Generate a brand-new token, store only its hash, and hand the
    plaintext back exactly once. Rotating always turns the webhook on and
    always invalidates whatever token existed before -- there is no grace
    period where both the old and new token work."""
    team_or_404(team_id, user)
    token = secrets.token_urlsafe(32)
    repository.set_webhook_token(team_id, token_hash(token))
    return {"token": token, "enabled": True}


@router.post("/disable")
def disable_webhook(team_id: str, user: dict = Depends(current_user)) -> Dict[str, Any]:
    team_or_404(team_id, user)
    repository.set_webhook_enabled(team_id, False)
    return {"enabled": False}


@router.patch("")
def set_webhook_message(team_id: str, body: WebhookMessageIn,
                        user: dict = Depends(current_user)) -> Dict[str, Any]:
    team_or_404(team_id, user)
    repository.set_webhook_message(team_id, body.message or "")
    return {"message": body.message or ""}


def _authenticate(team_id: str, authorization: str) -> Dict[str, Any]:
    """Shared bearer-token check for every public webhook endpoint (trigger
    and result polling). Constant-time compare against the stored hash,
    per-team rate limit, and one generic 404 for every kind of rejection."""
    bucket = f"webhook:{team_id}"
    wait = ratelimit.locked_for(bucket)
    if wait > 0:
        raise HTTPException(429, f"Too many attempts. Try again in {int(wait) + 1}s.",
                            headers={"Retry-After": str(int(wait) + 1)})

    team = repository.get_team(team_id)  # no user_id filter: the caller has no session
    presented = (authorization or "")
    if presented.lower().startswith("bearer "):
        presented = presented[7:]
    presented = presented.strip()

    valid = bool(
        team and team.get("webhook_enabled") and team.get("webhook_token_hash")
        and presented
        and hmac.compare_digest(token_hash(presented), team["webhook_token_hash"]))
    if not valid:
        ratelimit.note_failure(bucket, "webhook")
        raise HTTPException(404, "No such webhook.")
    ratelimit.clear(bucket)
    return team


@router.post("/trigger", status_code=202)
async def trigger_webhook(team_id: str, request: Request,
                          authorization: str = Header(default="")) -> Dict[str, Any]:
    """Public: no current_user dependency. Authenticated instead by the
    bearer token itself, compared in constant time against the stored
    hash. Rate-limited per team using the same bucket mechanism that
    throttles login attempts, so brute-forcing a token is no cheaper than
    brute-forcing a password.

    Every rejection -- no such team, webhook turned off, wrong token --
    answers identically (404, generic message) so a prober can't learn
    which part was wrong. Only a fully correct, enabled token ever learns
    anything about the team at all.

    The request body is read leniently rather than as a required, typed
    Pydantic model: the callers of a webhook are cron services, Zapier,
    bare curl commands and the like, many of which send no body at all
    (or send one that isn't JSON). None of that should fail the simple
    common case of "just fire it" -- only a JSON body with a non-empty
    "message" field is ever used, and anything else is silently ignored
    in favor of the team's own configured message."""
    team = _authenticate(team_id, authorization)

    override = ""
    try:
        payload = await request.json()
        if isinstance(payload, dict):
            override = (payload.get("message") or "").strip()
    except Exception:
        pass

    if team.get("active") == 0:
        raise HTTPException(409, "This team is switched off.")
    message = override or team.get("webhook_message") or ""
    if not message:
        message = ((team.get("spec") or {}).get("main_agent") or {}).get("goal", "")

    run_id = scheduler.fire_team(team, message, note="started by its webhook")
    if run_id is None:
        # The spec failed to validate or the owner account is gone -- not
        # the caller's fault, and not something a retry will fix.
        raise HTTPException(409, "This team can't be run right now.")
    return {"ok": True, "run_id": run_id}


@router.post("/ask")
def ask_team(team_id: str, body: AskIn,
             authorization: str = Header(default="")) -> Dict[str, Any]:
    """Public, bearer-token authenticated, and synchronous: give the team a
    task and wait (up to `wait` seconds) for its answer. This is what Dify
    and other tool callers need; trigger + poll stays for fire-and-forget.
    If the run is still going when the wait ends, finished is false and the
    run_id can be polled with GET /runs/{run_id}."""
    team = _authenticate(team_id, authorization)
    if team.get("active") == 0:
        raise HTTPException(409, "This team is switched off.")
    run_id = scheduler.fire_team(team, body.message.strip(),
                                 note="asked through the API")
    if run_id is None:
        raise HTTPException(409, "This team can't be run right now.")
    deadline = time.time() + body.wait
    run = runs_repo.get_run(run_id) or {}
    while not run.get("finished") and time.time() < deadline:
        time.sleep(0.5)
        run = runs_repo.get_run(run_id) or {}
    return {"run_id": run_id, "finished": bool(run.get("finished")),
            "status": run.get("status") or "running",
            "answer": (run.get("answer") or "")[:delivery.MAX_ANSWER_CHARS]}


@router.get("/dify-tool")
def dify_tool_schema(team_id: str, request: Request,
                     user: dict = Depends(current_user)) -> Dict[str, Any]:
    """Owner-only: the OpenAPI document to import into Dify as a custom
    tool. The server address comes from how this request reached us."""
    team = team_or_404(team_id, user)
    return dify_tool.schema(team, str(request.base_url))


@router.get("/runs/{run_id}")
def poll_run(run_id: str, team_id: str,
             authorization: str = Header(default="")) -> Dict[str, Any]:
    """Public, bearer-token authenticated: lets whoever fired the webhook
    fetch the outcome with the same token. Only runs of THIS team are ever
    visible, and a run of another team looks exactly like a missing one."""
    team = _authenticate(team_id, authorization)
    run = runs_repo.get_run(run_id)
    if not run or run.get("team_id") != team_id:
        raise HTTPException(404, "No such run.")
    payload = delivery.build_payload(team, run)
    payload["finished"] = bool(run.get("finished"))
    for k in ("text", "content", "event"):
        payload.pop(k, None)
    return payload


# ---- result delivery (owner-only management) ------------------------------

@router.get("/delivery")
def delivery_status(team_id: str, user: dict = Depends(current_user)) -> Dict[str, Any]:
    team_or_404(team_id, user)
    return repository.delivery_info(team_id, user["id"])


@router.patch("/delivery")
def update_delivery(team_id: str, body: DeliveryIn,
                 user: dict = Depends(current_user)) -> Dict[str, Any]:
    """Set or clear the delivery URL. A new secret is generated (and
    returned once) whenever a URL is set where none existed; changing the
    URL alone keeps the existing secret. An empty url turns delivery off."""
    team = team_or_404(team_id, user)
    url = (body.url or "").strip()
    if not url:
        repository.set_delivery(team_id, "", None)
        return {"url": "", "configured": False, "last": ""}
    err = delivery.check_url(url)
    if err:
        raise HTTPException(400, err)
    secret = None
    if not team.get("delivery_secret"):
        secret = secrets.token_urlsafe(32)
    repository.set_delivery(team_id, url, secret)
    out = repository.delivery_info(team_id, user["id"])
    if secret:
        out["secret"] = secret
    return out


@router.post("/delivery/rotate")
def rotate_delivery_secret(team_id: str, user: dict = Depends(current_user)) -> Dict[str, Any]:
    team = team_or_404(team_id, user)
    if not team.get("delivery_url"):
        raise HTTPException(400, "Set a delivery URL first.")
    secret = secrets.token_urlsafe(32)
    repository.set_delivery(team_id, team["delivery_url"], secret)
    return {"secret": secret}


@router.post("/delivery/test")
def test_delivery(team_id: str, user: dict = Depends(current_user)) -> Dict[str, Any]:
    team = team_or_404(team_id, user)
    if not team.get("delivery_url") or not team.get("delivery_secret"):
        raise HTTPException(400, "Set a delivery URL first.")
    err = delivery.check_url(team["delivery_url"])
    if err:
        raise HTTPException(400, err)
    ok, detail = delivery.send_test(team)
    return {"ok": ok, "detail": detail}
