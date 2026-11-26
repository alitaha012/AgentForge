"""WhatsApp (Meta's Cloud API) as a way to talk to a team.

Unlike Telegram, WhatsApp pushes messages to us, so the server must be
reachable from the internet at /api/whatsapp/<team>/webhook. The owner gives a
team the phone-number id, an access token and the app secret from the Meta
developer console. Every delivery is checked against the app secret
(X-Hub-Signature-256), and a number can only use the team after the owner has
made a one-time code and that number has sent "link CODE"; everyone else is
told the number is private. A message from a linked number runs the team and
the answer is sent back when the run ends.

Nothing here may raise into the rest of the app.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import re
import secrets
import threading
import time
import urllib.error
import urllib.request
from typing import Any, Dict, List, Optional

from ...core.db import DB, LOCK
from ...security import ratelimit

API_HOST = "https://graph.facebook.com/v21.0"
PAIR_TTL_S = 15 * 60
MAX_NUMBERS = 10
MAX_TASK_CHARS = 4000
CHUNK = 3800            # WhatsApp allows 4096; leave room
RUN_WAIT_S = 15 * 60
SEEN_KEEP = 200         # message ids remembered, so Meta's retries do nothing
ID_RE = re.compile(r"^\d{5,20}$")


class WhatsAppError(Exception):
    pass


def _http_api(token: str, method: str, path: str, body: Optional[dict] = None,
              timeout: int = 20) -> Any:
    """The one place that talks to Meta. Tests replace `transport`."""
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(
        f"{API_HOST}{path}", data=data, method=method,
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as e:
        try:
            msg = (json.loads(e.read().decode("utf-8")).get("error") or {}).get("message")
        except Exception:
            msg = None
        raise WhatsAppError(msg or f"WhatsApp answered {e.code}.")
    except Exception as e:
        raise WhatsAppError(f"Could not reach WhatsApp ({type(e).__name__}).")


transport = _http_api


# ---- storage -----------------------------------------------------------

def get(team_id: str) -> Optional[Dict[str, Any]]:
    row = DB.execute("SELECT * FROM whatsapp_link WHERE team_id=?", (team_id,)).fetchone()
    if not row:
        return None
    d = dict(row)
    for k in ("numbers", "seen"):
        try:
            d[k] = json.loads(d.get(k) or "[]")
        except ValueError:
            d[k] = []
    return d


def phone_in_use(phone_id: str, except_team: str = "") -> bool:
    return bool(DB.execute("SELECT 1 FROM whatsapp_link WHERE phone_id=? AND team_id<>?",
                           (phone_id, except_team)).fetchone())


def save(team_id: str, phone_id: str, token: str, app_secret: str, display: str) -> None:
    with LOCK:
        DB.execute(
            "INSERT INTO whatsapp_link (team_id,phone_id,token,app_secret,verify_token,display,"
            "enabled,numbers,seen,updated) VALUES (?,?,?,?,?,?,1,'[]','[]',?) "
            "ON CONFLICT(team_id) DO UPDATE SET phone_id=excluded.phone_id, token=excluded.token, "
            "app_secret=excluded.app_secret, display=excluded.display, enabled=1, numbers='[]', "
            "seen='[]', pair_hash=NULL, pair_expires=NULL, last_error='', updated=excluded.updated",
            (team_id, phone_id, token, app_secret, secrets.token_urlsafe(16), display, time.time()))
        DB.commit()


def _set(team_id: str, **fields: Any) -> None:
    keys = list(fields)
    with LOCK:
        DB.execute("UPDATE whatsapp_link SET " + ",".join(f"{k}=?" for k in keys)
                   + " WHERE team_id=?", [fields[k] for k in keys] + [team_id])
        DB.commit()


def set_enabled(team_id: str, on: bool) -> None:
    _set(team_id, enabled=1 if on else 0)


def remove(team_id: str) -> None:
    with LOCK:
        DB.execute("DELETE FROM whatsapp_link WHERE team_id=?", (team_id,))
        DB.commit()


def _hash(code: str) -> str:
    return hashlib.sha256(code.strip().upper().encode()).hexdigest()


def new_pair_code(team_id: str) -> str:
    code = secrets.token_hex(4).upper()
    _set(team_id, pair_hash=_hash(code), pair_expires=time.time() + PAIR_TTL_S)
    return code


def _consume_code(link: Dict[str, Any], code: str) -> bool:
    ok = bool(code and link.get("pair_hash") and (link.get("pair_expires") or 0) > time.time()
              and secrets.compare_digest(_hash(code), link["pair_hash"]))
    if ok:
        _set(link["team_id"], pair_hash=None, pair_expires=None)
    return ok


def unlink_number(team_id: str, number: str) -> bool:
    link = get(team_id)
    if not link:
        return False
    keep = [n for n in link["numbers"] if n["id"] != number]
    if len(keep) == len(link["numbers"]):
        return False
    _set(team_id, numbers=json.dumps(keep))
    return True


def info(team_id: str, base_url: str = "") -> Dict[str, Any]:
    link = get(team_id)
    if not link:
        return {"configured": False, "enabled": False, "number": "", "numbers": [],
                "pairing": False, "error": "", "webhook_url": "", "verify_token": ""}
    return {"configured": True, "enabled": bool(link["enabled"]),
            "number": link.get("display") or "", "numbers": link["numbers"],
            "pairing": bool(link.get("pair_hash") and (link.get("pair_expires") or 0) > time.time()),
            "error": link.get("last_error") or "",
            "webhook_url": f"{base_url.rstrip('/')}/api/whatsapp/{team_id}/webhook" if base_url else "",
            "verify_token": link["verify_token"]}


def verify_credentials(phone_id: str, token: str, app_secret: str) -> str:
    """Ask Meta which number this is; returns it, or raises."""
    if not ID_RE.match(phone_id or ""):
        raise WhatsAppError("The phone number id should be digits only.")
    if len(token or "") < 20:
        raise WhatsAppError("That does not look like an access token.")
    if len(app_secret or "") < 16:
        raise WhatsAppError("That does not look like an app secret.")
    me = transport(token, "GET", f"/{phone_id}?fields=display_phone_number,verified_name") or {}
    return me.get("display_phone_number") or me.get("verified_name") or phone_id


# ---- sending -----------------------------------------------------------

def send(link: Dict[str, Any], to: str, text: str) -> None:
    text = (text or "").strip() or "(empty)"
    for i in range(0, len(text), CHUNK):
        try:
            transport(link["token"], "POST", f"/{link['phone_id']}/messages",
                      {"messaging_product": "whatsapp", "to": to, "type": "text",
                       "text": {"body": text[i:i + CHUNK]}})
        except WhatsAppError as e:
            _set(link["team_id"], last_error=str(e)[:200])
            return


def _deliver_when_done(link: Dict[str, Any], to: str, run_id: str, name: str) -> None:
    from ..runs import repository as runs_repo
    deadline = time.time() + RUN_WAIT_S
    while time.time() < deadline:
        run = runs_repo.get_run(run_id)
        if run and run.get("finished"):
            status = run.get("status") or ""
            answer = (run.get("answer") or "").strip()
            if status == "done" and answer:
                send(link, to, answer)
            elif status == "done":
                send(link, to, f"{name} finished but had nothing to say.")
            else:
                send(link, to, f"{name} {'was cancelled' if status == 'cancelled' else 'failed'}."
                     + (f"\n\n{answer}" if answer else ""))
            return
        time.sleep(2)
    send(link, to, f"{name} is still working. Check the dashboard for the result.")


# ---- one incoming message ----------------------------------------------

def handle_message(team: Dict[str, Any], link: Dict[str, Any], msg: Dict[str, Any],
                   name: str = "", wait: bool = False) -> str:
    """Act on one message. Returns a short tag (for tests): ignored, private,
    paired, bad-code, unlinked, status, started, off, unsupported, duplicate."""
    sender = re.sub(r"\D", "", str(msg.get("from") or ""))
    mid = str(msg.get("id") or "")
    if not sender:
        return "ignored"
    if mid:
        if mid in link["seen"]:
            return "duplicate"
        _set(link["team_id"], seen=json.dumps((link["seen"] + [mid])[-SEEN_KEEP:]))
    text = ((msg.get("text") or {}).get("body") or "").strip() if msg.get("type") == "text" else ""
    who = name or sender
    linked = any(n["id"] == sender for n in link["numbers"])
    bucket = f"whatsapp:{link['team_id']}"
    low = text.lower()

    if low.startswith("link") and not linked:
        code = text[4:].strip()
        if ratelimit.locked_for(bucket):
            return "private"
        if _consume_code(link, code):
            ratelimit.clear(bucket)
            if len(link["numbers"]) >= MAX_NUMBERS:
                send(link, sender, "Too many numbers are linked to this team.")
                return "private"
            _set(link["team_id"], numbers=json.dumps(link["numbers"] + [{"id": sender, "name": who}]))
            send(link, sender, f"Linked to {team.get('name') or 'your team'}. Send a task and the "
                 "team will work on it. Send STOP to unlink this number.")
            return "paired"
        ratelimit.note_failure(bucket, "whatsapp")
        send(link, sender, "This number is private. Ask its owner for a new link code, "
             "then send: link CODE")
        return "bad-code"

    if not linked:
        send(link, sender, "This number is private. Ask its owner for a link code, "
             "then send: link CODE")
        return "private"
    if low in ("stop", "unlink"):
        unlink_number(link["team_id"], sender)
        send(link, sender, "Unlinked. Send: link CODE with a new code to link again.")
        return "unlinked"
    if low == "status":
        from ..runs import repository as runs_repo
        rows = runs_repo.list_runs(team["user_id"], limit=1)
        last = rows[0]["status"] if rows else "no runs yet"
        send(link, sender, f"{team.get('name')}: last run {last}.")
        return "status"
    if not text:
        send(link, sender, "I can only read text messages for now.")
        return "unsupported"
    if team.get("active") == 0:
        send(link, sender, "This team is switched off.")
        return "off"

    from ..runs import scheduler
    run_id = scheduler.fire_team(team, text[:MAX_TASK_CHARS],
                                 note="started from WhatsApp", source="manual")
    if run_id is None:
        send(link, sender, "This team can't be run right now.")
        return "off"
    send(link, sender, "On it. I will send the answer here when it is ready.")
    t = threading.Thread(target=_deliver_when_done,
                         args=(link, sender, run_id, team.get("name") or "The team"),
                         daemon=True, name=f"agentforge-wa-{run_id}")
    t.start()
    if wait:
        t.join(30)
    return "started"


# ---- the webhook ---------------------------------------------------------

def signature_ok(link: Dict[str, Any], raw: bytes, header: str) -> bool:
    want = "sha256=" + hmac.new(link["app_secret"].encode(), raw, hashlib.sha256).hexdigest()
    return hmac.compare_digest(want, header or "")


def check_subscription(link: Optional[Dict[str, Any]], mode: str, token: str) -> bool:
    """Meta's one-time handshake when the webhook is saved in its console."""
    return bool(link and mode == "subscribe" and token
                and hmac.compare_digest(token, link["verify_token"]))


def process(team_id: str, payload: Dict[str, Any], wait: bool = False) -> int:
    """Handle a verified delivery. Returns how many messages were seen."""
    from ..teams import repository as teams_repo
    link = get(team_id)
    team = teams_repo.get_team(team_id)
    if not link or not link["enabled"] or not team:
        return 0
    n = 0
    for entry in payload.get("entry") or []:
        for ch in entry.get("changes") or []:
            val = ch.get("value") or {}
            if (val.get("metadata") or {}).get("phone_number_id") != link["phone_id"]:
                continue
            names = {c.get("wa_id"): (c.get("profile") or {}).get("name")
                     for c in val.get("contacts") or []}
            for m in val.get("messages") or []:
                n += 1
                try:
                    link = get(team_id) or link
                    handle_message(team, link, m, name=names.get(m.get("from")) or "", wait=wait)
                except Exception:
                    pass
    return n
