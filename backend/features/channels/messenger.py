"""Facebook Messenger as a way to talk to a team.

Like any Meta webhook channel, Messenger pushes messages to us, so the server
must be reachable from the internet at /api/messenger/<team>/webhook. The owner
gives a team the Page access token and the app secret from the Meta developer
console. Every delivery is checked against the app secret (X-Hub-Signature-256,
over the raw bytes), and a person can only use the team after the owner has
made a one-time code and that person has sent "link CODE" to the Page;
everyone else is told the Page is private. A message from a linked person runs
the team and the answer is sent back when the run ends. Like the Telegram bot,
each chat keeps a short memory of the last few exchanges ("/new" clears it).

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
from typing import Any, Dict, Optional

from ...core.db import DB, LOCK
from ...security import ratelimit
from . import chat_memory

API_HOST = "https://graph.facebook.com/v21.0"
PAIR_TTL_S = 15 * 60
MAX_PEOPLE = 10
MAX_TASK_CHARS = 4000
CHUNK = 1900            # Messenger allows 2000 characters per message
RUN_WAIT_S = 15 * 60
SEEN_KEEP = 200         # message ids remembered, so Meta's retries do nothing
ID_RE = re.compile(r"^\d{5,25}$")


class MessengerError(Exception):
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
        raise MessengerError(msg or f"Messenger answered {e.code}.")
    except Exception as e:
        raise MessengerError(f"Could not reach Messenger ({type(e).__name__}).")


transport = _http_api


# ---- storage -----------------------------------------------------------

def get(team_id: str) -> Optional[Dict[str, Any]]:
    row = DB.execute("SELECT * FROM messenger_link WHERE team_id=?", (team_id,)).fetchone()
    if not row:
        return None
    d = dict(row)
    for k in ("people", "seen"):
        try:
            d[k] = json.loads(d.get(k) or "[]")
        except ValueError:
            d[k] = []
    return d


def page_in_use(page_id: str, except_team: str = "") -> bool:
    return bool(DB.execute("SELECT 1 FROM messenger_link WHERE page_id=? AND team_id<>?",
                           (page_id, except_team)).fetchone())


def save(team_id: str, page_id: str, token: str, app_secret: str, display: str) -> None:
    with LOCK:
        DB.execute(
            "INSERT INTO messenger_link (team_id,page_id,token,app_secret,verify_token,display,"
            "enabled,people,seen,updated) VALUES (?,?,?,?,?,?,1,'[]','[]',?) "
            "ON CONFLICT(team_id) DO UPDATE SET page_id=excluded.page_id, token=excluded.token, "
            "app_secret=excluded.app_secret, display=excluded.display, enabled=1, people='[]', "
            "seen='[]', pair_hash=NULL, pair_expires=NULL, last_error='', updated=excluded.updated",
            (team_id, page_id, token, app_secret, secrets.token_urlsafe(16), display, time.time()))
        DB.commit()


def _set(team_id: str, **fields: Any) -> None:
    keys = list(fields)
    with LOCK:
        DB.execute("UPDATE messenger_link SET " + ",".join(f"{k}=?" for k in keys)
                   + " WHERE team_id=?", [fields[k] for k in keys] + [team_id])
        DB.commit()


def set_enabled(team_id: str, on: bool) -> None:
    _set(team_id, enabled=1 if on else 0)


def remove(team_id: str) -> None:
    with LOCK:
        DB.execute("DELETE FROM messenger_link WHERE team_id=?", (team_id,))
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


def unlink_person(team_id: str, person: str) -> bool:
    link = get(team_id)
    if not link:
        return False
    keep = [p for p in link["people"] if p["id"] != person]
    if len(keep) == len(link["people"]):
        return False
    _set(team_id, people=json.dumps(keep))
    return True


def info(team_id: str, base_url: str = "") -> Dict[str, Any]:
    link = get(team_id)
    if not link:
        return {"configured": False, "enabled": False, "page": "", "people": [],
                "pairing": False, "error": "", "webhook_url": "", "verify_token": ""}
    return {"configured": True, "enabled": bool(link["enabled"]),
            "page": link.get("display") or "",
            "people": [{"id": p["id"], "name": p.get("name") or p["id"]} for p in link["people"]],
            "pairing": bool(link.get("pair_hash") and (link.get("pair_expires") or 0) > time.time()),
            "error": link.get("last_error") or "",
            "webhook_url": f"{base_url.rstrip('/')}/api/messenger/{team_id}/webhook" if base_url else "",
            "verify_token": link["verify_token"]}


def verify_credentials(token: str, app_secret: str) -> Dict[str, str]:
    """Ask Meta which Page this token belongs to; returns {id, name}, or raises."""
    if len(token or "") < 20:
        raise MessengerError("That does not look like a Page access token.")
    if len(app_secret or "") < 16:
        raise MessengerError("That does not look like an app secret.")
    me = transport(token, "GET", "/me?fields=id,name") or {}
    pid = str(me.get("id") or "")
    if not ID_RE.match(pid):
        raise MessengerError("That token is not for a Facebook Page. Use a Page access token.")
    return {"id": pid, "name": me.get("name") or pid}


# ---- sending -----------------------------------------------------------

def send(link: Dict[str, Any], to: str, text: str) -> None:
    text = (text or "").strip() or "(empty)"
    for i in range(0, len(text), CHUNK):
        try:
            transport(link["token"], "POST", "/me/messages",
                      {"recipient": {"id": to}, "messaging_type": "RESPONSE",
                       "message": {"text": text[i:i + CHUNK]}})
        except MessengerError as e:
            _set(link["team_id"], last_error=str(e)[:200])
            return


def _remember(team_id: str, person: str, question: str, answer: str) -> None:
    """Add a finished exchange to the chat's memory. Re-reads the link so a
    pairing or unlink that happened meanwhile is not overwritten."""
    link = get(team_id)
    if not link:
        return
    people = link["people"]
    rec = next((p for p in people if p["id"] == person), None)
    if rec is None:
        return
    chat_memory.remember(rec, question, answer)
    _set(team_id, people=json.dumps(people))


def _deliver_when_done(link: Dict[str, Any], to: str, run_id: str, name: str,
                       question: str = "") -> None:
    from ..runs import repository as runs_repo
    deadline = time.time() + RUN_WAIT_S
    while time.time() < deadline:
        run = runs_repo.get_run(run_id)
        if run and run.get("finished"):
            status = run.get("status") or ""
            answer = (run.get("answer") or "").strip()
            if status == "done" and answer:
                send(link, to, answer)
                _remember(link["team_id"], to, question, answer)
            elif status == "done":
                send(link, to, f"{name} finished but had nothing to say.")
            else:
                send(link, to, f"{name} {'was cancelled' if status == 'cancelled' else 'failed'}."
                     + (f"\n\n{answer}" if answer else ""))
            return
        time.sleep(2)
    send(link, to, f"{name} is still working. Check the dashboard for the result.")


# ---- one incoming message ----------------------------------------------

def handle_message(team: Dict[str, Any], link: Dict[str, Any], event: Dict[str, Any],
                   wait: bool = False) -> str:
    """Act on one messaging event. Returns a short tag (for tests): ignored,
    private, paired, bad-code, unlinked, new, status, started, off, unsupported,
    duplicate."""
    sender = str((event.get("sender") or {}).get("id") or "")
    msg = event.get("message") or {}
    if not ID_RE.match(sender) or not msg or msg.get("is_echo"):
        return "ignored"
    mid = str(msg.get("mid") or "")
    if mid:
        if mid in link["seen"]:
            return "duplicate"
        _set(link["team_id"], seen=json.dumps((link["seen"] + [mid])[-SEEN_KEEP:]))
    text = str(msg.get("text") or "").strip()
    rec = next((p for p in link["people"] if p["id"] == sender), None)
    bucket = f"messenger:{link['team_id']}"
    low = text.lower()

    if low.startswith("link") and rec is None:
        code = text[4:].strip()
        if ratelimit.locked_for(bucket):
            return "private"
        if _consume_code(link, code):
            ratelimit.clear(bucket)
            if len(link["people"]) >= MAX_PEOPLE:
                send(link, sender, "Too many people are linked to this team.")
                return "private"
            _set(link["team_id"], people=json.dumps(link["people"] + [{"id": sender, "name": sender}]))
            send(link, sender, f"Linked to {team.get('name') or 'your team'}. Send a task and the "
                 "team will work on it. Send STOP to unlink, or NEW to start a fresh conversation.")
            return "paired"
        ratelimit.note_failure(bucket, "messenger")
        send(link, sender, "This page is private. Ask its owner for a new link code, "
             "then send: link CODE")
        return "bad-code"

    if rec is None:
        send(link, sender, "This page is private. Ask its owner for a link code, "
             "then send: link CODE")
        return "private"
    if low in ("stop", "unlink"):
        unlink_person(link["team_id"], sender)
        send(link, sender, "Unlinked. Send: link CODE with a new code to link again.")
        return "unlinked"
    if low in ("new", "/new"):
        people = link["people"]
        r = next((p for p in people if p["id"] == sender), None)
        if r is not None:
            chat_memory.forget(r)
            _set(link["team_id"], people=json.dumps(people))
        send(link, sender, "Okay, starting fresh. The team will not use anything said before.")
        return "new"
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
    run_id = scheduler.fire_team(team, chat_memory.with_context(rec, text[:MAX_TASK_CHARS]),
                                 note="started from Messenger", source="manual")
    if run_id is None:
        send(link, sender, "This team can't be run right now.")
        return "off"
    send(link, sender, "On it. I will send the answer here when it is ready.")
    t = threading.Thread(target=_deliver_when_done,
                         args=(link, sender, run_id, team.get("name") or "The team",
                               text[:MAX_TASK_CHARS]),
                         daemon=True, name=f"agentforge-ms-{run_id}")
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
    if not link or not link["enabled"] or not team or payload.get("object") != "page":
        return 0
    n = 0
    for entry in payload.get("entry") or []:
        if str(entry.get("id") or "") != link["page_id"]:
            continue
        for ev in entry.get("messaging") or []:
            if not ev.get("message"):
                continue
            n += 1
            try:
                link = get(team_id) or link
                handle_message(team, link, ev, wait=wait)
            except Exception:
                pass
    return n
