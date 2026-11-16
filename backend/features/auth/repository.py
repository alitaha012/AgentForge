"""Accounts and their live sessions, as rows."""
from __future__ import annotations

import json
import time
from typing import Any, Dict, List, Optional

from ...core.db import DB, LOCK, nid


# ---------------------------------------------------------------- accounts
def create_user(username: str, pwd_hash: str) -> str:
    uid = nid()
    # The first account to exist is the admin; later ones are ordinary users.
    first = DB.execute("SELECT COUNT(*) c FROM users").fetchone()["c"] == 0
    DB.execute("INSERT INTO users (id,username,pwd,created,last_login,is_admin)"
               " VALUES (?,?,?,?,?,?)",
               (uid, username, pwd_hash, time.time(), None, 1 if first else 0))
    DB.commit()
    return uid


def find_user(username: str) -> Optional[Dict[str, Any]]:
    row = DB.execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
    return dict(row) if row else None


def get_user(user_id: str) -> Optional[Dict[str, Any]]:
    row = DB.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()
    return dict(row) if row else None


def touch_user(user_id: str) -> None:
    DB.execute("UPDATE users SET last_login=? WHERE id=?", (time.time(), user_id))
    DB.commit()


def set_user_password(user_id: str, pwd_hash: str) -> None:
    DB.execute("UPDATE users SET pwd=? WHERE id=?", (pwd_hash, user_id))
    DB.commit()


def user_count() -> int:
    return DB.execute("SELECT COUNT(*) c FROM users").fetchone()["c"]


def is_admin(user_id: str) -> bool:
    row = DB.execute("SELECT is_admin FROM users WHERE id=?", (user_id,)).fetchone()
    return bool(row and row["is_admin"])


# ---------------------------------------------------------------- grants
def set_allowed_toolsets(user_id: str, names) -> None:
    """Which toolsets this account may grant. None means the default policy."""
    with LOCK:
        DB.execute("UPDATE users SET allowed_toolsets=? WHERE id=?",
                   (json.dumps(sorted(names)) if names is not None else None,
                    user_id))
        DB.commit()


def allowed_toolsets(user_id: str):
    row = DB.execute("SELECT allowed_toolsets FROM users WHERE id=?",
                     (user_id,)).fetchone()
    if not row or not row["allowed_toolsets"]:
        return None
    try:
        return set(json.loads(row["allowed_toolsets"]))
    except (TypeError, ValueError):
        return None


# ---------------------------------------------------------------- sessions
def create_auth_session(token_hash: str, user_id: str, expires: float,
                        agent: str = "", ip: str = "") -> None:
    # Columns named explicitly: an older database that gained its newer
    # columns by ALTER has them in a different order than a fresh one.
    DB.execute("INSERT OR REPLACE INTO auth_sessions "
               "(token_hash,user_id,created,expires,last_used,agent,ip) "
               "VALUES (?,?,?,?,?,?,?)",
               (token_hash, user_id, time.time(), expires,
                time.time(), (agent or "")[:200], ip or ""))
    DB.execute("DELETE FROM auth_sessions WHERE expires < ?", (time.time(),))
    DB.commit()


def get_auth_session(token_hash: str) -> Optional[Dict[str, Any]]:
    row = DB.execute("SELECT * FROM auth_sessions WHERE token_hash=?",
                     (token_hash,)).fetchone()
    return dict(row) if row else None


def delete_auth_session(token_hash: str) -> None:
    DB.execute("DELETE FROM auth_sessions WHERE token_hash=?", (token_hash,))
    DB.commit()


def delete_user_auth_sessions(user_id: str) -> None:
    DB.execute("DELETE FROM auth_sessions WHERE user_id=?", (user_id,))
    DB.commit()


def touch_auth_session(token_hash: str) -> None:
    """Record that a session was used, so a stale one is recognisable."""
    with LOCK:
        DB.execute("UPDATE auth_sessions SET last_used=? WHERE token_hash=?",
                   (time.time(), token_hash))
        DB.commit()


def list_auth_sessions(user_id: str) -> List[Dict[str, Any]]:
    """A user's live sessions. Never the token, only its shape and age."""
    rows = DB.execute(
        "SELECT token_hash,created,last_used,agent,ip,expires FROM auth_sessions "
        "WHERE user_id=? AND expires > ? ORDER BY last_used DESC",
        (user_id, time.time())).fetchall()
    return [{"id": r["token_hash"][:12], "created": r["created"],
             "last_used": r["last_used"], "agent": r["agent"] or "",
             "ip": r["ip"] or "", "expires": r["expires"]} for r in rows]


def revoke_other_sessions(user_id: str, keep_hash: str) -> int:
    """Sign out everywhere else, keeping the session asking for it."""
    with LOCK:
        cur = DB.execute(
            "DELETE FROM auth_sessions WHERE user_id=? AND token_hash<>?",
            (user_id, keep_hash))
        DB.commit()
    return cur.rowcount or 0
