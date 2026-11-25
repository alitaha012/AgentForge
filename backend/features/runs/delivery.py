"""Result delivery: tell the outside world when a run finished.

Scheduled and webhook runs happen with nobody watching, so without this their
answers just sit in the dashboard. A team may carry a delivery URL; when any
run of that team ends -- manual, scheduled or webhook -- we POST a signed JSON
summary to it. One URL covers Slack/Discord incoming webhooks, Zapier, n8n,
Make, or the owner's own server.

The URL is supplied by a user and we make a request to it from the server, so
this module is the SSRF boundary: only http(s), no credentials in the URL,
every resolved address must be globally routable (no loopback/private/link-
local/metadata ranges), the connection is pinned to the address we validated
(a hostname that re-resolves to something internal between check and connect
gets nowhere), redirects are never followed, and the whole exchange has a
timeout and a size cap. Nothing in here may raise into a caller: a dead
endpoint must never affect the run that triggered it.
"""
from __future__ import annotations

import hashlib
import hmac
import http.client
import ipaddress
import json
import os
import socket
import ssl
import threading
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse

from ..teams import repository as teams_repo
from . import repository as runs_repo

TIMEOUT_S = 10
# First attempt immediately, then back off. A receiver that is briefly down
# (a deploy, a cold start) gets two more chances; a permanently wrong URL
# stops costing anything after the first 4xx.
BACKOFF_S = (0, 2, 6)
MAX_ANSWER_CHARS = 20000
MAX_RESPONSE_READ = 4096
# Slack's incoming webhooks want "text", Discord's want "content" (and cap it
# at 2000 chars), so every payload carries a short human summary under both.
SUMMARY_CHARS = 1800


def allow_private() -> bool:
    """Dev/test escape hatch -- delivering to localhost is legitimate while
    developing a receiver, and the test suite needs it. Off by default."""
    return os.getenv("AGENTFORGE_DELIVERY_ALLOW_PRIVATE", "") == "1"


def _is_public(ip: ipaddress._BaseAddress) -> bool:
    mapped = getattr(ip, "ipv4_mapped", None)
    if mapped is not None:
        ip = mapped
    return ip.is_global


def resolve_public(host: str, port: int) -> Tuple[List[str], str]:
    """Resolve `host` and return (addresses, error). Every address must be
    public; one internal answer among several poisons the lot."""
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except OSError:
        return [], "that host name does not resolve"
    addrs: List[str] = []
    for info in infos:
        addr = info[4][0]
        if addr not in addrs:
            addrs.append(addr)
    if not addrs:
        return [], "that host name does not resolve"
    if not allow_private():
        for a in addrs:
            try:
                if not _is_public(ipaddress.ip_address(a.split("%")[0])):
                    return [], ("that address is private or internal; "
                                "only public endpoints are allowed")
            except ValueError:
                return [], "that address could not be understood"
    return addrs, ""


def check_url(url: str) -> str:
    """Return "" if `url` is acceptable, else a plain-language reason."""
    url = (url or "").strip()
    if not url:
        return "The delivery URL is empty."
    if len(url) > 2000:
        return "The delivery URL is too long."
    try:
        p = urlparse(url)
        port = p.port
    except ValueError:
        return "That is not a valid URL."
    if p.scheme not in ("http", "https"):
        return "The delivery URL must start with http:// or https://."
    if not p.hostname:
        return "The delivery URL has no host name."
    if p.username or p.password:
        return "Put credentials in the receiver, not in the URL."
    _, err = resolve_public(p.hostname, port or (443 if p.scheme == "https" else 80))
    if err:
        return f"Can't deliver there: {err}."
    return ""


def sign(secret: str, timestamp: str, body: bytes) -> str:
    mac = hmac.new(secret.encode("utf-8"),
                   timestamp.encode("ascii") + b"." + body, hashlib.sha256)
    return "sha256=" + mac.hexdigest()


def _iso(ts: Optional[float]) -> Optional[str]:
    if not ts:
        return None
    return datetime.fromtimestamp(float(ts), timezone.utc).isoformat()


def build_payload(team: Dict[str, Any], run: Dict[str, Any],
                  event: str = "run.finished") -> Dict[str, Any]:
    answer = run.get("answer") or ""
    truncated = len(answer) > MAX_ANSWER_CHARS
    status = run.get("status") or ""
    name = team.get("name") or "team"
    head = {"done": "finished", "failed": "failed",
            "cancelled": "was cancelled"}.get(status, status or "ended")
    summary = f"{name} {head}."
    if answer:
        summary += "\n\n" + answer
    summary = summary[:SUMMARY_CHARS]
    created, finished = run.get("created"), run.get("finished")
    return {
        "event": event,
        "text": summary,       # Slack
        "content": summary,    # Discord
        "team_id": team.get("id"),
        "team_name": name,
        "run_id": run.get("id"),
        "status": status,
        "message": run.get("message") or "",
        "answer": answer[:MAX_ANSWER_CHARS],
        "answer_truncated": truncated,
        "started_at": _iso(created),
        "finished_at": _iso(finished),
        "duration_s": (round(float(finished) - float(created), 1)
                       if created and finished else None),
        "usage": {
            "input_tokens": run.get("input_tokens"),
            "output_tokens": run.get("output_tokens"),
            "estimated_cost_usd": run.get("estimated_cost_usd"),
            "cost_status": run.get("cost_status"),
        },
    }


def build_test_payload(team: Dict[str, Any], test_run: Dict[str, Any]) -> Dict[str, Any]:
    """The message for a finished test suite: what ran, what failed, what
    got worse, in one line a person can read in a chat app."""
    sm = test_run.get("summary") or {}
    status = test_run.get("status") or ""
    name = team.get("name") or "team"
    failing = [r["name"] for r in (test_run.get("results") or [])
               if not r.get("passed")]
    if status in ("failed", "interrupted"):
        text = f"Tests for {name} could not finish ({status})."
        if sm.get("error"):
            text += f" {sm['error']}"
    else:
        text = (f"Tests for {name}: {sm.get('passed', 0)}/{sm.get('cases', 0)} "
                f"passed.")
        if sm.get("regressions"):
            text += " Got worse: " + ", ".join(sm["regressions"]) + "."
        if failing:
            text += " Failing: " + ", ".join(failing) + "."
        if sm.get("fixed"):
            text += " Got better: " + ", ".join(sm["fixed"]) + "."
    text = text[:SUMMARY_CHARS]
    return {
        "event": "tests.finished",
        "text": text,
        "content": text,
        "team_id": team.get("id"),
        "team_name": name,
        "run_id": test_run.get("id"),
        "test_run_id": test_run.get("id"),
        "status": status,
        "version": sm.get("version"),
        "cases": sm.get("cases"),
        "passed": sm.get("passed"),
        "failed": sm.get("failed"),
        "pass_rate": sm.get("pass_rate"),
        "regressions": sm.get("regressions") or [],
        "fixed": sm.get("fixed") or [],
        "failing": failing,
        "cost_usd": sm.get("cost"),
        "seconds": sm.get("seconds"),
        "started_at": _iso(test_run.get("started")),
        "finished_at": _iso(test_run.get("finished")),
    }


def deliver_test_run(team: Dict[str, Any], test_run: Dict[str, Any]) -> Optional[bool]:
    """Post a finished suite to the team's delivery URL. None = no delivery
    URL is set up, so there is nowhere to send it."""
    if not team.get("delivery_url") or not team.get("delivery_secret"):
        return None
    ok, detail = _send(team, build_test_payload(team, test_run))
    teams_repo.set_delivery_last(team["id"], _stamp(ok, detail))
    return ok


def _post_once(url: str, body: bytes, headers: Dict[str, str]) -> Tuple[int, str]:
    """One POST, connection pinned to a validated address, no redirects.
    Returns (status, ""), or (0, reason) when it never got an HTTP answer."""
    p = urlparse(url)
    https = p.scheme == "https"
    port = p.port or (443 if https else 80)
    addrs, err = resolve_public(p.hostname, port)
    if err:
        return 0, err
    sock = None
    try:
        sock = socket.create_connection((addrs[0], port), timeout=TIMEOUT_S)
        if https:
            sock = ssl.create_default_context().wrap_socket(
                sock, server_hostname=p.hostname)
        conn = http.client.HTTPSConnection if https else http.client.HTTPConnection
        c = conn(p.hostname, port, timeout=TIMEOUT_S)
        c.sock = sock          # use our pinned socket instead of re-resolving
        path = (p.path or "/") + (("?" + p.query) if p.query else "")
        c.request("POST", path, body=body, headers=headers)
        r = c.getresponse()
        r.read(MAX_RESPONSE_READ)
        status = r.status
        c.close()
        return status, ""
    except (OSError, http.client.HTTPException) as e:
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass
        return 0, f"{type(e).__name__}: {e}"[:200]


def _send(team: Dict[str, Any], payload: Dict[str, Any],
          attempts: Tuple[int, ...] = BACKOFF_S) -> Tuple[bool, str]:
    """Deliver `payload`, retrying transient failures. Returns (ok, detail)."""
    url, secret = team.get("delivery_url") or "", team.get("delivery_secret") or ""
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    detail = "no attempt made"
    for wait in attempts:
        if wait:
            time.sleep(wait)
        ts = str(int(time.time()))
        headers = {
            "Content-Type": "application/json; charset=utf-8",
            "User-Agent": "AgentForge-Delivery/1",
            "X-AgentForge-Event": payload.get("event", ""),
            "X-AgentForge-Delivery": str(payload.get("run_id") or ""),
            "X-AgentForge-Timestamp": ts,
            "X-AgentForge-Signature": sign(secret, ts, body),
        }
        status, reason = _post_once(url, body, headers)
        if 200 <= status < 300:
            return True, f"HTTP {status}"
        if status:
            detail = f"HTTP {status}"
            # A 4xx means the receiver understood and said no; retrying the
            # same request won't change that -- except "slow down"/"timeout".
            if 400 <= status < 500 and status not in (408, 429):
                return False, detail
        else:
            detail = reason
    return False, detail


def _stamp(ok: bool, detail: str) -> str:
    when = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    return f"{'delivered' if ok else 'failed'} · {detail} · {when}"


def deliver_run(run_id: str) -> Optional[bool]:
    """Deliver a finished run's summary. None = nothing configured."""
    try:
        run = runs_repo.get_run(run_id)
        if not run:
            return None
        team = teams_repo.get_team(run["team_id"])
        if not team or not team.get("delivery_url") or not team.get("delivery_secret"):
            return None
        ok, detail = _send(team, build_payload(team, run))
        teams_repo.set_delivery_last(team["id"], _stamp(ok, detail))
        return ok
    except Exception:
        return False


def send_test(team: Dict[str, Any]) -> Tuple[bool, str]:
    """A one-shot, no-retry test ping so the owner can check their receiver."""
    payload = build_payload(
        team, {"id": "test", "status": "done", "message": "test ping",
               "answer": "This is a test delivery from AgentForge.",
               "created": time.time(), "finished": time.time()},
        event="test")
    ok, detail = _send(team, payload, attempts=(0,))
    teams_repo.set_delivery_last(team["id"], _stamp(ok, detail))
    return ok, detail


def deliver_in_background(run_id: str) -> None:
    """Fire-and-forget: the run's own stream must never wait on a receiver."""
    threading.Thread(target=deliver_run, args=(run_id,), daemon=True,
                     name=f"agentforge-delivery-{run_id}").start()
