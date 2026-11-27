"""Build and run teams from Telegram.

One bot per *account* (not per team). Once the owner has linked a chat with a
one-time code, that chat can:

  - just talk: every plain message goes to the same interview the web builder
    uses, and the reply comes back in the chat;
  - /build     create the drafted team (same checks as the web "Create" button);
  - /spec      show the team drafted so far;
  - /new       forget this conversation and start another team;
  - /teams     list the account's teams;
  - /run NAME TASK   give a team a task; the answer comes back when it ends;
  - /stop      unlink this chat.

It reuses telegram.py's transport, so tests replace one function for both.
Nothing here may raise into the rest of the app.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import urllib.parse
import threading
import time
from typing import Any, Dict, List, Optional

from fastapi import HTTPException

from ...core.db import DB, LOCK
from . import telegram as tg

PAIR_TTL_S = 15 * 60
MAX_CHATS = 5
MAX_TASK_CHARS = 4000
_PROGRESS = re.compile(r"<progress>.*?</progress>", re.S)
OFFER_TTL_S = 30 * 60
_YES = {"yes", "y", "yeah", "yep", "ok", "okay", "sure", "please", "create", "do it", "نعم", "اي", "ايوا", "أيوة", "اه"}
_NO = {"no", "n", "nope", "not now", "later", "skip", "لا", "لاحقا", "مش هلق"}
_YES_WORDS = {"yes", "y", "yeah", "yep", "ok", "okay", "sure", "please", "create", "نعم", "اي", "ايوا", "أيوة", "اه"}
_NO_WORDS = {"no", "n", "nope", "not", "later", "skip", "لا", "لاحقا"}


def _answer(low: str) -> Optional[str]:
    """Read a short reply to the bot offer: 'yes', 'yes i want a telegram bot',
    'no thanks'. Anything longer is a new message for the interview."""
    exact = low.strip(" .!")
    if exact in _YES:
        return "yes"
    if exact in _NO:
        return "no"
    words = re.findall(r"[\w\u0600-\u06ff']+", low.lower())
    if not words or len(words) > 8:
        return None
    if any(w in _NO_WORDS for w in words):
        return "no"
    if any(w in _YES_WORDS for w in words):
        return "yes"
    return None

_THREADS: Dict[str, threading.Thread] = {}
_TLOCK = threading.Lock()
_started = False


# ---- storage -----------------------------------------------------------

def get(user_id: str) -> Optional[Dict[str, Any]]:
    row = DB.execute("SELECT * FROM builder_bot WHERE user_id=?", (user_id,)).fetchone()
    if not row:
        return None
    d = dict(row)
    try:
        d["chats"] = json.loads(d.get("chats") or "[]")
    except ValueError:
        d["chats"] = []
    return d


def token_in_use(token: str, except_user: str = "") -> bool:
    return bool(DB.execute("SELECT 1 FROM builder_bot WHERE token=? AND user_id<>?",
                           (token, except_user)).fetchone())


def save_token(user_id: str, token: str, bot: str) -> None:
    with LOCK:
        DB.execute(
            "INSERT INTO builder_bot (user_id,token,bot,enabled,chats,offset,updated) "
            "VALUES (?,?,?,1,'[]',0,?) ON CONFLICT(user_id) DO UPDATE SET "
            "token=excluded.token, bot=excluded.bot, enabled=1, chats='[]', offset=0, "
            "pair_hash=NULL, pair_expires=NULL, last_error='', updated=excluded.updated",
            (user_id, token, bot, time.time()))
        DB.commit()


def _set(user_id: str, **fields: Any) -> None:
    keys = list(fields)
    with LOCK:
        DB.execute("UPDATE builder_bot SET " + ",".join(f"{k}=?" for k in keys)
                   + " WHERE user_id=?", [fields[k] for k in keys] + [user_id])
        DB.commit()


def set_enabled(user_id: str, on: bool) -> None:
    _set(user_id, enabled=1 if on else 0)


def remove(user_id: str) -> None:
    with LOCK:
        DB.execute("DELETE FROM builder_bot WHERE user_id=?", (user_id,))
        DB.commit()


def _hash(code: str) -> str:
    return hashlib.sha256(code.strip().upper().encode()).hexdigest()


def new_pair_code(user_id: str) -> str:
    code = secrets.token_hex(4).upper()
    _set(user_id, pair_hash=_hash(code), pair_expires=time.time() + PAIR_TTL_S)
    return code


def _consume_code(link: Dict[str, Any], code: str) -> bool:
    ok = bool(code and link.get("pair_hash") and (link.get("pair_expires") or 0) > time.time()
              and secrets.compare_digest(_hash(code), link["pair_hash"]))
    if ok:
        _set(link["user_id"], pair_hash=None, pair_expires=None)
    return ok


def _write_chats(user_id: str, chats: List[dict]) -> None:
    _set(user_id, chats=json.dumps(chats))


def unlink_chat(user_id: str, chat_id: int) -> bool:
    link = get(user_id)
    if not link:
        return False
    keep = [c for c in link["chats"] if c["id"] != chat_id]
    if len(keep) == len(link["chats"]):
        return False
    _write_chats(user_id, keep)
    return True


def info(user_id: str) -> Dict[str, Any]:
    link = get(user_id)
    if not link:
        return {"configured": False, "enabled": False, "bot": "", "chats": [],
                "pairing": False, "error": ""}
    return {"configured": True, "enabled": bool(link["enabled"]), "bot": link.get("bot") or "",
            "chats": [{"id": c["id"], "name": c.get("name") or ""} for c in link["chats"]],
            "pairing": bool(link.get("pair_hash") and (link.get("pair_expires") or 0) > time.time()),
            "error": link.get("last_error") or ""}


# ---- helpers used by the conversation ---------------------------------

def _say(link: Dict[str, Any], chat_id: int, text: str) -> None:
    tg.send(link["token"], chat_id, text)


def _typing(link: Dict[str, Any], chat_id: int) -> None:
    try:
        tg._call(link["token"], "sendChatAction", {"chat_id": chat_id, "action": "typing"}, timeout=10)
    except tg.TelegramError:
        pass


def _set_chat(user_id: str, chat_id: int, **fields: Any) -> None:
    link = get(user_id)
    if not link:
        return
    for c in link["chats"]:
        if c["id"] == chat_id:
            c.update(fields)
    _write_chats(user_id, link["chats"])


def _set_session(user_id: str, chat_id: int, session: Optional[str]) -> None:
    _set_chat(user_id, chat_id, session=session)


def _session_for(user: dict, link: Dict[str, Any], chat: dict) -> str:
    from ..interview import repository as iv_repo
    sid = chat.get("session")
    if sid and iv_repo.session_owner(sid) == user["id"]:
        return sid
    sid = iv_repo.create_session(user["id"])
    _set_session(link["user_id"], chat["id"], sid)
    return sid


def _summary(spec: Dict[str, Any]) -> str:
    main = spec.get("main_agent") or {}
    subs = spec.get("sub_agents") or []
    lines = [f"Team: {spec.get('team_name') or '(unnamed)'}"]
    if main.get("goal"):
        lines.append(f"Goal: {main['goal']}")
    for a in subs:
        if a.get("active", True):
            lines.append(f"- {a.get('name')}: {a.get('role')}")
    return "\n".join(lines)


def _find_team(user_id: str, name: str) -> Optional[dict]:
    from ..teams import repository as teams_repo
    name = name.strip().lower()
    for t in teams_repo.list_teams(user_id):
        if (t.get("name") or "").lower() == name:
            return t
    return None


HELP = ("I help you build and run agent teams.\n"
        "Just tell me what you want done and I will ask what I need to know.\n\n"
        "/build  create the team I drafted\n"
        "/spec   show the draft\n"
        "/new    start over with another team\n"
        "/teams  list your teams\n"
        "/run NAME TASK  give a team a task\n"
        "/bot NAME  give a team its own Telegram bot\n"
        "/stop   unlink this chat")


# ---- giving a team its own bot (Telegram "managed bots") --------------------

def _username_for(team_name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", (team_name or "").lower()).strip("_")[:18] or "team"
    return f"{slug}_{secrets.token_hex(2)}_bot"


def _can_create_bots(link: Dict[str, Any]) -> bool:
    try:
        me = tg._call(link["token"], "getMe", timeout=15) or {}
    except tg.TelegramError:
        return False
    return bool(me.get("can_manage_bots"))


def _creation_url(link: Dict[str, Any], team_name: str) -> str:
    return (f"https://t.me/newbot/{link.get('bot') or ''}/{_username_for(team_name)}?"
            + urllib.parse.urlencode({"name": (team_name or "Team")[:64]}))


def _offer_bot(link, user, chat_id, team_id: str, team_name: str) -> str:
    """Ask the owner to confirm creating a bot for this team (one tap)."""
    manager = link.get("bot") or ""
    if not _can_create_bots(link):
        _say(link, chat_id, "I can create a Telegram bot for this team, but first turn on "
             f"Bot Management Mode for @{manager} in @BotFather. Then send /bot {team_name}.")
        _set_chat(user["id"], chat_id, offer=None)
        return "bot-needs-setup"
    url = _creation_url(link, team_name)
    _set_chat(user["id"], chat_id, offer={"team_id": team_id, "team": team_name,
                                          "expires": time.time() + OFFER_TTL_S})
    _say(link, chat_id, f"Tap to create the bot for {team_name}, then confirm in Telegram "
         f"(you can change its name there):\n{url}\n\n"
         "I will connect it to the team and tell you when it is ready.")
    return "bot-link"


def offer_for_team(user: dict, team_id: str, team_name: str) -> Dict[str, Any]:
    """The web page's version of the same offer. Telegram tells us who
    confirmed by their Telegram id, which is also their private chat id, so the
    owner must already have a chat linked to the builder bot; the offer is
    placed on those chats and _managed() finishes the job when it arrives."""
    link = get(user["id"])
    if not link:
        return {"state": "no-bot"}
    if not link["chats"]:
        return {"state": "no-chat", "bot": link.get("bot") or ""}
    if not _can_create_bots(link):
        return {"state": "needs-mode", "bot": link.get("bot") or ""}
    offer = {"team_id": team_id, "team": team_name, "expires": time.time() + OFFER_TTL_S}
    for c in link["chats"]:
        c["offer"] = offer
    _write_chats(user["id"], link["chats"])
    return {"state": "ready", "bot": link.get("bot") or "", "url": _creation_url(link, team_name),
            "expires_in": OFFER_TTL_S}


def _clear_offers(user_id: str, team_id: str) -> None:
    link = get(user_id)
    if not link:
        return
    for c in link["chats"]:
        if (c.get("offer") or {}).get("team_id") == team_id:
            c["offer"] = None
    _write_chats(user_id, link["chats"])


def _pending_offer(chat: dict) -> Optional[dict]:
    o = chat.get("offer")
    return o if o and (o.get("expires") or 0) > time.time() else None


def _managed(link: Dict[str, Any], mb: Dict[str, Any]) -> str:
    """Telegram says a bot was created for us to manage."""
    from ..teams import repository as teams_repo
    owner_tg = (mb.get("user") or {}).get("id")
    new = mb.get("bot") or {}
    chat = next((c for c in link["chats"] if c["id"] == owner_tg), None)
    offer = _pending_offer(chat) if chat else None
    if not offer or not new.get("id"):
        return "bot-ignored"        # not something this account asked for
    user_id = link["user_id"]
    team = teams_repo.get_team(offer["team_id"], user_id)
    if not team or team.get("role", "owner") != "owner":
        _say(link, owner_tg, "That team is gone, so I did not connect the new bot.")
        _set_chat(user_id, owner_tg, offer=None)
        return "bot-failed"
    try:
        token = tg._call(link["token"], "getManagedBotToken", {"user_id": new["id"]}, timeout=20)
        username = tg.verify_token(token)
    except tg.TelegramError as e:
        _say(link, owner_tg, f"The bot was created but I could not take it over: {e}")
        return "bot-failed"
    if tg.token_in_use(token, offer["team_id"]):
        _say(link, owner_tg, "That bot is already used by something else.")
        return "bot-failed"
    tg.save_token(offer["team_id"], token, username)
    tg._write_chats(offer["team_id"], [{"id": owner_tg, "name": chat.get("name") or str(owner_tg)}])
    for method, params in (
            ("setMyCommands", {"commands": [{"command": "status", "description": "Last run of this team"},
                                            {"command": "stop", "description": "Unlink this chat"}]}),
            ("setMyDescription", {"description": f"Give tasks to {offer['team']}. Send a message and the team gets to work."})):
        try:
            tg._call(token, method, params, timeout=15)
        except tg.TelegramError:
            pass
    _clear_offers(user_id, offer["team_id"])
    _say(link, owner_tg, f"Ready: @{username} is now {offer['team']}'s bot, and this chat is linked to it. "
         "Open it and send a task.")
    return "bot-created"


# ---- one incoming message ------------------------------------------------

def handle_update(link: Dict[str, Any], update: Dict[str, Any], wait: bool = False) -> str:
    """Returns a tag (for tests): ignored, private, paired, bad-code, help,
    unlinked, new, spec, no-spec, built, build-failed, teams, run, run-failed,
    chat, chat-failed, unsupported."""
    from ..auth import repository as accounts
    if update.get("managed_bot"):
        return _managed(link, update["managed_bot"])
    msg = update.get("message") or update.get("edited_message") or {}
    chat_obj = msg.get("chat") or {}
    chat_id = chat_obj.get("id")
    if chat_id is None or chat_obj.get("type") != "private":
        return "ignored"
    text = (msg.get("text") or "").strip()
    who = (msg.get("from") or {}).get("first_name") or chat_obj.get("first_name") or str(chat_id)
    user_id = link["user_id"]
    chat = next((c for c in link["chats"] if c["id"] == chat_id), None)

    if text.lower().startswith("/start"):
        code = text[6:].strip()
        if chat:
            _say(link, chat_id, "Already linked. Tell me what team you want, or send /help.")
            return "help"
        if _consume_code(link, code):
            if len(link["chats"]) >= MAX_CHATS:
                _say(link, chat_id, "Too many chats are linked to this account.")
                return "private"
            _write_chats(user_id, link["chats"] + [{"id": chat_id, "name": who, "session": None}])
            _say(link, chat_id, "Linked. " + HELP)
            return "paired"
        _say(link, chat_id, "This bot is private. Make a new link code in AgentForge, "
             "then send /start followed by the code.")
        return "bad-code" if code else "private"
    if not chat:
        _say(link, chat_id, "This bot is private. Make a link code in AgentForge, "
             "then send /start followed by the code.")
        return "private"

    user = accounts.get_user(user_id)
    if not user:
        return "ignored"
    low = text.lower()
    cmd = low.split()[0] if low.startswith("/") else ""

    if cmd == "/help":
        _say(link, chat_id, HELP)
        return "help"
    if cmd == "/stop":
        unlink_chat(user_id, chat_id)
        _say(link, chat_id, "Unlinked. Send /start with a new code to link again.")
        return "unlinked"
    if cmd == "/new":
        _set_chat(user_id, chat_id, session=None, offer=None)
        _say(link, chat_id, "Fresh start. What should the new team do?")
        return "new"
    if cmd == "/teams":
        from ..teams import repository as teams_repo
        rows = teams_repo.list_teams(user_id)
        _say(link, chat_id, "\n".join(
            f"- {t['name']}" + ("" if t.get("active", 1) else " (off)") for t in rows[:30])
            if rows else "No teams yet. Tell me what you want one to do.")
        return "teams"
    if cmd == "/run":
        return _run(link, user, chat_id, text, wait)
    if cmd == "/bot":
        from ..teams import repository as teams_repo
        t = _find_team(user_id, text[4:].strip())
        if not t:
            _say(link, chat_id, "Say it like this: /bot TEAMNAME. /teams lists your teams.")
            return "bot-failed"
        if t.get("role") != "owner":
            _say(link, chat_id, "Only a team's owner can give it a bot.")
            return "bot-failed"
        return _offer_bot(link, user, chat_id, t["id"], t["name"])
    offer = _pending_offer(chat)
    answer = _answer(low) if offer else None
    if answer == "yes":
        return _offer_bot(link, user, chat_id, offer["team_id"], offer["team"])
    if answer == "no":
        _set_chat(user_id, chat_id, offer=None)
        _say(link, chat_id, f"Okay. Send /bot {offer['team']} any time to give it a bot.")
        return "bot-declined"
    if cmd in ("/spec", "/build"):
        from ..interview import repository as iv_repo
        sid = chat.get("session")
        latest = iv_repo.latest_spec(sid) if sid else None
        if not latest:
            _say(link, chat_id, "Nothing is drafted yet. Tell me what the team should do first.")
            return "no-spec"
        if cmd == "/spec":
            _say(link, chat_id, _summary(latest["spec"]) + "\n\nSend /build to create it.")
            return "spec"
        return _build(link, user, chat_id, sid)
    if not text:
        _say(link, chat_id, "I can only read text messages for now.")
        return "unsupported"
    if text.startswith("/"):
        _say(link, chat_id, "I do not know that command. Send /help.")
        return "help"
    return _chat(link, user, chat, text)


def _chat(link, user, chat, text) -> str:
    from ..interview import router as iv
    from ..interview.models import ChatIn
    chat_id = chat["id"]
    sid = _session_for(user, link, chat)
    _typing(link, chat_id)
    try:
        out = iv.chat(ChatIn(session_id=sid, message=text[:tg.MAX_TASK_CHARS]), user)
    except HTTPException as e:
        _say(link, chat_id, f"I could not answer: {e.detail}")
        return "chat-failed"
    except Exception:
        _say(link, chat_id, "I could not answer right now. Try again in a moment.")
        return "chat-failed"
    reply = _PROGRESS.sub("", out.get("reply") or "").strip() or "(no reply)"
    errs = [i for i in out.get("issues") or [] if i.get("level") == "error"]
    if out.get("spec"):
        reply += "\n\n" + _summary(out["spec"])
        reply += ("\n\nSend /build to create it, or tell me what to change." if out.get("ready")
                  else "\n\nThere is still something to fix: " + "; ".join(
                      str(i.get("message") or i.get("detail") or "") for i in errs)[:300])
    _say(link, chat_id, reply)
    return "chat"


def _build(link, user, chat_id, sid) -> str:
    from ..interview import router as iv
    from ..interview.models import ConfirmIn
    _typing(link, chat_id)
    try:
        out = iv.confirm(sid, ConfirmIn(), user)
    except HTTPException as e:
        _say(link, chat_id, f"I could not create it: {e.detail}")
        return "build-failed"
    except Exception:
        _say(link, chat_id, "I could not create the team right now. Try again in a moment.")
        return "build-failed"
    if not out.get("created"):
        why = "; ".join(str(i.get("message") or i.get("detail") or "")
                        for i in out.get("issues") or [] if i.get("level") == "error")
        _say(link, chat_id, "The team has a problem, so I did not create it: " + (why[:400] or "unknown"))
        return "build-failed"
    from ..interview import repository as iv_repo
    spec = (iv_repo.latest_spec(sid) or {}).get("spec") or {}
    name = spec.get("team_name") or "The team"
    _set_chat(user["id"], chat_id, session=None, offer={
        "team_id": out.get("team_id"), "team": name, "expires": time.time() + OFFER_TTL_S})
    _say(link, chat_id, f"Created {name}. Send /run {name} followed by a task to try it.\n\n"
         "Do you also want a Telegram bot just for this team, so you can give it tasks from its own chat? "
         "Reply yes or no.")
    return "built"


def _run(link, user, chat_id, text, wait) -> str:
    from ..runs import scheduler
    rest = text.split(None, 1)[1] if len(text.split(None, 1)) > 1 else ""
    from ..teams import repository as teams_repo
    teams = sorted(teams_repo.list_teams(user["id"]), key=lambda t: -len(t.get("name") or ""))
    team = next((t for t in teams if (t.get("name") or "")
                 and rest.lower().startswith((t["name"] or "").lower() + " ")), None)
    task = rest[len(team["name"]):].strip() if team else ""
    if not team or not task:
        _say(link, chat_id, "Say it like this: /run TEAMNAME what to do. /teams lists your teams.")
        return "run-failed"
    if team.get("role") not in ("owner", "operator"):
        _say(link, chat_id, "You can only watch that team, not run it.")
        return "run-failed"
    full = teams_repo.get_team(team["id"])
    if not full or full.get("active") == 0:
        _say(link, chat_id, "That team is switched off.")
        return "run-failed"
    run_id = scheduler.fire_team(full, task[:MAX_TASK_CHARS],
                                 note="started from the Telegram builder bot", source="manual")
    if run_id is None:
        _say(link, chat_id, "That team can't be run right now.")
        return "run-failed"
    _say(link, chat_id, "On it. I will send the answer here when it is ready.")
    t = threading.Thread(target=tg._deliver_when_done,
                         args=(link["token"], chat_id, run_id, team["name"]),
                         daemon=True, name=f"agentforge-bb-{run_id}")
    t.start()
    if wait:
        t.join(30)
    return "run"


# ---- polling -------------------------------------------------------------

def poll_once(user_id: str, wait_s: int = 0, wait: bool = False) -> int:
    link = get(user_id)
    if not link or not link["enabled"]:
        return 0
    try:
        updates = tg._call(link["token"], "getUpdates",
                           {"offset": link.get("offset") or 0, "timeout": wait_s,
                            "allowed_updates": ["message", "managed_bot"]}, timeout=wait_s + 15) or []
    except tg.TelegramError as e:
        _set(user_id, last_error=str(e)[:200])
        raise
    if link.get("last_error"):
        _set(user_id, last_error="")
    n = 0
    for u in updates:
        _set(user_id, offset=int(u["update_id"]) + 1)   # never replay a crashing message
        link = get(user_id) or link
        try:
            handle_update(link, u, wait=wait)
        except Exception:
            pass
        n += 1
    return n


def _worker(user_id: str) -> None:
    pause = 3
    while True:
        link = get(user_id)
        if not link or not link["enabled"]:
            break
        try:
            poll_once(user_id, wait_s=20)
            pause = 1
        except tg.TelegramError:
            time.sleep(min(pause, 60))
            pause = min(pause * 2, 60)
        except Exception:
            time.sleep(5)
    with _TLOCK:
        _THREADS.pop(user_id, None)


def _loop() -> None:
    while True:
        try:
            rows = DB.execute("SELECT user_id FROM builder_bot WHERE enabled=1").fetchall()
            with _TLOCK:
                for r in rows:
                    t = _THREADS.get(r["user_id"])
                    if not t or not t.is_alive():
                        t = threading.Thread(target=_worker, args=(r["user_id"],), daemon=True,
                                             name=f"agentforge-builderbot-{r['user_id']}")
                        _THREADS[r["user_id"]] = t
                        t.start()
        except Exception:
            pass
        time.sleep(10)


def start() -> None:
    """Start the background poller. Idempotent. Off when AGENTFORGE_TELEGRAM=0."""
    global _started
    if os.getenv("AGENTFORGE_TELEGRAM", "1") == "0":
        return
    with _TLOCK:
        if _started:
            return
        _started = True
    threading.Thread(target=_loop, daemon=True, name="agentforge-builderbot-manager").start()
