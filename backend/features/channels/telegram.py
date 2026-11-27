"""Telegram as a way to talk to a team.

The owner gives a team a bot token (from @BotFather). The server then asks
Telegram for new messages itself (long polling), so nothing has to be
reachable from the internet. A chat can only use the bot after the owner has
made a one-time pairing code and that chat has sent it; everyone else is told
the bot is private. A message from a paired chat runs the team, and the answer
is sent back to that chat when the run ends.

Nothing here may raise into the rest of the app: a Telegram outage must never
affect a run or a request.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Dict, List, Optional

from ...core.db import DB, LOCK
from . import chat_memory

API_HOST = "https://api.telegram.org"
TOKEN_RE = re.compile(r"^\d{6,12}:[A-Za-z0-9_-]{30,}$")
PAIR_TTL_S = 15 * 60
MAX_CHATS = 10
MAX_TASK_CHARS = 4000
CHUNK = 4000
RUN_WAIT_S = 15 * 60

_THREADS: Dict[str, threading.Thread] = {}
_TLOCK = threading.Lock()
_started = False


class TelegramError(Exception):
    pass


def _http_api(token: str, method: str, params: Optional[dict] = None,
              timeout: int = 30) -> Any:
    """The one place that talks to Telegram. Tests replace `transport`."""
    data = urllib.parse.urlencode(
        {k: (json.dumps(v) if isinstance(v, (dict, list)) else v)
         for k, v in (params or {}).items()}).encode()
    req = urllib.request.Request(f"{API_HOST}/bot{token}/{method}", data=data)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body = json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        try:
            body = json.loads(e.read().decode("utf-8"))
        except Exception:
            raise TelegramError(f"Telegram answered {e.code}.")
    except Exception as e:
        raise TelegramError(f"Could not reach Telegram ({type(e).__name__}).")
    if not body.get("ok"):
        raise TelegramError(body.get("description") or "Telegram refused the request.")
    return body.get("result")


transport = _http_api


def _call(token: str, method: str, params: Optional[dict] = None, timeout: int = 30):
    return transport(token, method, params, timeout)


# ---- storage -----------------------------------------------------------

def get(team_id: str) -> Optional[Dict[str, Any]]:
    row = DB.execute("SELECT * FROM telegram_link WHERE team_id=?", (team_id,)).fetchone()
    if not row:
        return None
    d = dict(row)
    try:
        d["chats"] = json.loads(d.get("chats") or "[]")
    except ValueError:
        d["chats"] = []
    return d


def token_in_use(token: str, except_team: str = "") -> bool:
    row = DB.execute("SELECT team_id FROM telegram_link WHERE token=? AND team_id<>?",
                     (token, except_team)).fetchone()
    if row:
        return True
    try:  # the account-level builder bot may not exist in a bare test database
        return bool(DB.execute("SELECT 1 FROM builder_bot WHERE token=?", (token,)).fetchone())
    except Exception:
        return False


def save_token(team_id: str, token: str, bot: str) -> None:
    with LOCK:
        DB.execute(
            "INSERT INTO telegram_link (team_id,token,bot,enabled,chats,offset,updated) "
            "VALUES (?,?,?,1,'[]',0,?) ON CONFLICT(team_id) DO UPDATE SET "
            "token=excluded.token, bot=excluded.bot, enabled=1, chats='[]', offset=0, "
            "pair_hash=NULL, pair_expires=NULL, last_error='', updated=excluded.updated",
            (team_id, token, bot, time.time()))
        DB.commit()


def _set(team_id: str, **fields: Any) -> None:
    keys = list(fields)
    with LOCK:
        DB.execute("UPDATE telegram_link SET " + ",".join(f"{k}=?" for k in keys)
                   + " WHERE team_id=?", [fields[k] for k in keys] + [team_id])
        DB.commit()


def set_enabled(team_id: str, on: bool) -> None:
    _set(team_id, enabled=1 if on else 0)


def remove(team_id: str) -> None:
    with LOCK:
        DB.execute("DELETE FROM telegram_link WHERE team_id=?", (team_id,))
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


def _write_chats(team_id: str, chats: List[dict]) -> None:
    _set(team_id, chats=json.dumps(chats))


def unlink_chat(team_id: str, chat_id: int) -> bool:
    link = get(team_id)
    if not link:
        return False
    keep = [c for c in link["chats"] if c["id"] != chat_id]
    if len(keep) == len(link["chats"]):
        return False
    _write_chats(team_id, keep)
    return True


def info(team_id: str) -> Dict[str, Any]:
    link = get(team_id)
    if not link:
        return {"configured": False, "enabled": False, "bot": "", "chats": [],
                "pairing": False, "error": ""}
    return {"configured": True, "enabled": bool(link["enabled"]), "bot": link.get("bot") or "",
            "chats": link["chats"],
            "pairing": bool(link.get("pair_hash") and (link.get("pair_expires") or 0) > time.time()),
            "error": link.get("last_error") or ""}


def verify_token(token: str) -> str:
    """Ask Telegram who the bot is; returns its username or raises."""
    if not TOKEN_RE.match(token or ""):
        raise TelegramError("That does not look like a bot token.")
    me = _call(token, "getMe", timeout=15) or {}
    return me.get("username") or ""


# ---- sending -----------------------------------------------------------

def send(token: str, chat_id: int, text: str) -> None:
    text = (text or "").strip() or "(empty)"
    for i in range(0, len(text), CHUNK):
        try:
            _call(token, "sendMessage", {"chat_id": chat_id, "text": text[i:i + CHUNK]},
                  timeout=20)
        except TelegramError:
            return


def _remember(team_id: str, chat_id: int, question: str, answer: str) -> None:
    """Add a finished exchange to the chat's memory. Re-reads the link so a
    pairing or unlink that happened meanwhile is not overwritten."""
    link = get(team_id)
    if not link:
        return
    chats = link["chats"]
    chat = next((c for c in chats if c["id"] == chat_id), None)
    if chat is None:
        return
    chat_memory.remember(chat, question, answer)
    _write_chats(team_id, chats)


def _deliver_when_done(token: str, chat_id: int, run_id: str, name: str,
                       team_id: str = "", question: str = "") -> None:
    from ..runs import repository as runs_repo
    deadline = time.time() + RUN_WAIT_S
    while time.time() < deadline:
        run = runs_repo.get_run(run_id)
        if run and run.get("finished"):
            status = run.get("status") or ""
            answer = (run.get("answer") or "").strip()
            if status == "done" and answer:
                send(token, chat_id, answer)
                if team_id:
                    _remember(team_id, chat_id, question, answer)
            elif status == "done":
                send(token, chat_id, f"{name} finished but had nothing to say.")
            else:
                send(token, chat_id, f"{name} {'was cancelled' if status == 'cancelled' else 'failed'}."
                     + (f"\n\n{answer}" if answer else ""))
            return
        time.sleep(2)
    send(token, chat_id, f"{name} is still working. Check the dashboard for the result.")


# ---- handling one incoming message -------------------------------------

def handle_update(team: Dict[str, Any], link: Dict[str, Any], update: Dict[str, Any],
                  wait: bool = False) -> str:
    """Act on one Telegram update. Returns a short tag of what happened
    (used by tests): ignored, private, paired, bad-code, stopped, status,
    started, off, unsupported, unlinked."""
    msg = update.get("message") or update.get("edited_message") or {}
    chat = msg.get("chat") or {}
    chat_id = chat.get("id")
    if chat_id is None or chat.get("type") != "private":
        return "ignored"
    token = link["token"]
    text = (msg.get("text") or "").strip()
    who = (msg.get("from") or {}).get("first_name") or chat.get("first_name") or str(chat_id)
    paired = any(c["id"] == chat_id for c in link["chats"])

    if text.lower().startswith("/start"):
        code = text[6:].strip()
        if paired:
            send(token, chat_id, "Already linked. Send a task and the team will work on it.")
            return "status"
        if _consume_code(link, code):
            if len(link["chats"]) >= MAX_CHATS:
                send(token, chat_id, "Too many chats are linked to this team.")
                return "private"
            _write_chats(link["team_id"], link["chats"] + [{"id": chat_id, "name": who}])
            send(token, chat_id, f"Linked to {team.get('name') or 'your team'}. "
                 "Send a task and the team will work on it. It remembers the last few messages; /new starts fresh. /stop unlinks this chat.")
            return "paired"
        send(token, chat_id, "This bot is private. Ask its owner for a new link code, "
             "then send /start followed by the code.")
        return "bad-code" if code else "private"

    if not paired:
        send(token, chat_id, "This bot is private. Ask its owner for a link code, "
             "then send /start followed by the code.")
        return "private"
    if text.lower() == "/stop":
        unlink_chat(link["team_id"], chat_id)
        send(token, chat_id, "Unlinked. Send /start with a new code to link again.")
        return "unlinked"
    if text.lower() == "/new":
        chats = link["chats"]
        chat_rec = next((c for c in chats if c["id"] == chat_id), None)
        if chat_rec is not None:
            chat_memory.forget(chat_rec)
            _write_chats(link["team_id"], chats)
        send(token, chat_id, "Okay, starting fresh. The team will not use anything said before.")
        return "new"
    if text.lower() == "/status":
        from ..runs import repository as runs_repo
        rows = runs_repo.list_runs(team["user_id"], limit=1)
        last = rows[0]["status"] if rows else "no runs yet"
        send(token, chat_id, f"{team.get('name')}: last run {last}.")
        return "status"
    if not text:
        send(token, chat_id, "I can only read text messages for now.")
        return "unsupported"
    if team.get("active") == 0:
        send(token, chat_id, "This team is switched off.")
        return "off"

    from ..runs import scheduler
    chat_rec = next((c for c in link["chats"] if c["id"] == chat_id), {})
    run_id = scheduler.fire_team(team, chat_memory.with_context(chat_rec, text[:MAX_TASK_CHARS]),
                                 note="started from Telegram", source="manual")
    if run_id is None:
        send(token, chat_id, "This team can't be run right now.")
        return "off"
    send(token, chat_id, "On it. I will send the answer here when it is ready.")
    t = threading.Thread(target=_deliver_when_done,
                         args=(token, chat_id, run_id, team.get("name") or "The team",
                               link["team_id"], text[:MAX_TASK_CHARS]),
                         daemon=True, name=f"agentforge-tg-{run_id}")
    t.start()
    if wait:
        t.join(30)
    return "started"


# ---- polling -----------------------------------------------------------

def poll_once(team_id: str, wait_s: int = 0, wait: bool = False) -> int:
    """Fetch and handle new messages for one team. Returns how many."""
    from ..teams import repository as teams_repo
    link = get(team_id)
    if not link or not link["enabled"]:
        return 0
    try:
        updates = _call(link["token"], "getUpdates",
                        {"offset": link.get("offset") or 0, "timeout": wait_s,
                         "allowed_updates": ["message"]}, timeout=wait_s + 15) or []
    except TelegramError as e:
        _set(team_id, last_error=str(e)[:200])
        raise
    if link.get("last_error"):
        _set(team_id, last_error="")
    team = teams_repo.get_team(team_id)
    n = 0
    for u in updates:
        # Move the offset first: a message that crashes the handler must not
        # come back forever.
        _set(team_id, offset=int(u["update_id"]) + 1)
        link = get(team_id) or link
        if team:
            try:
                handle_update(team, link, u, wait=wait)
            except Exception:
                pass
        n += 1
    return n


def _worker(team_id: str) -> None:
    pause = 3
    while True:
        link = get(team_id)
        if not link or not link["enabled"]:
            break
        try:
            poll_once(team_id, wait_s=20)
            pause = 1
        except TelegramError:
            time.sleep(min(pause, 60))
            pause = min(pause * 2, 60)
        except Exception:
            time.sleep(5)
    with _TLOCK:
        _THREADS.pop(team_id, None)


def _loop() -> None:
    while True:
        try:
            rows = DB.execute("SELECT team_id FROM telegram_link WHERE enabled=1").fetchall()
            with _TLOCK:
                for r in rows:
                    t = _THREADS.get(r["team_id"])
                    if not t or not t.is_alive():
                        t = threading.Thread(target=_worker, args=(r["team_id"],), daemon=True,
                                             name=f"agentforge-telegram-{r['team_id']}")
                        _THREADS[r["team_id"]] = t
                        t.start()
        except Exception:
            pass
        time.sleep(10)


def start() -> None:
    """Start the background poller. Idempotent. Off when
    AGENTFORGE_TELEGRAM=0 (tests and offline installs)."""
    global _started
    if os.getenv("AGENTFORGE_TELEGRAM", "1") == "0":
        return
    with _TLOCK:
        if _started:
            return
        _started = True
    threading.Thread(target=_loop, daemon=True, name="agentforge-telegram-manager").start()
