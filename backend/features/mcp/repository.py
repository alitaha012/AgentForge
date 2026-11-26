"""Connected tool servers, stored per user.

A server's credential (one header, usually "Authorization: Bearer ...") is
kept here and used for calls, but is never put in a view: the page and the
API only learn that one is set.
"""
from __future__ import annotations

import json
import re
import time
from typing import Any, Dict, List, Optional

from ...core.db import DB, LOCK, nid

MAX_SERVERS = 10
NAME_RE = re.compile(r"^[a-z][a-z0-9_]{0,23}$")
PREFIX = "mcp__"


def slug(text: str) -> str:
    s = re.sub(r"[^a-z0-9_]+", "_", (text or "").strip().lower()).strip("_")
    return s[:24]


def tool_key(name: str) -> str:
    """A model-friendly, \\w-only form of a tool's own name."""
    return re.sub(r"\W+", "_", name or "").strip("_")[:48] or "tool"


def full_name(server: str, key: str) -> str:
    return f"{PREFIX}{server}__{key}"


def _row(r) -> Dict[str, Any]:
    d = dict(r)
    d["kind"] = d.get("kind") or "mcp"
    try:
        d["tools"] = json.loads(d.get("tools") or "[]")
    except ValueError:
        d["tools"] = []
    return d


def view(d: Dict[str, Any]) -> Dict[str, Any]:
    """What the API may show: everything except the credential's value."""
    return {"id": d["id"], "name": d["name"], "url": d["url"],
            "kind": d.get("kind") or "mcp",
            "header_name": d.get("header_name") or "",
            "has_credential": bool(d.get("header_value")),
            "refreshed": d.get("refreshed") or 0,
            "last_error": d.get("last_error") or "",
            "tools": [{"key": t["key"], "name": t["name"],
                       "description": t.get("description", ""),
                       "read_only": bool(t.get("read_only")),
                       "enabled": bool(t.get("enabled")),
                       "full_name": full_name(d["name"], t["key"])}
                      for t in d["tools"]]}


def list_servers(user_id: str) -> List[Dict[str, Any]]:
    rows = DB.execute("SELECT * FROM mcp_servers WHERE user_id=? ORDER BY created",
                      (user_id,)).fetchall()
    return [_row(r) for r in rows]


def get_server(user_id: str, sid: str) -> Optional[Dict[str, Any]]:
    r = DB.execute("SELECT * FROM mcp_servers WHERE id=? AND user_id=?",
                   (sid, user_id)).fetchone()
    return _row(r) if r else None


def find_by_name(user_id: str, name: str) -> Optional[Dict[str, Any]]:
    r = DB.execute("SELECT * FROM mcp_servers WHERE name=? AND user_id=?",
                   (name, user_id)).fetchone()
    return _row(r) if r else None


def create(user_id: str, name: str, url: str, header_name: str,
           header_value: str, kind: str = "mcp") -> str:
    sid = nid()
    with LOCK:
        DB.execute("INSERT INTO mcp_servers (id,user_id,name,url,header_name,"
                   "header_value,created,kind) VALUES (?,?,?,?,?,?,?,?)",
                   (sid, user_id, name, url, header_name, header_value,
                    time.time(), kind))
        DB.commit()
    return sid


def update(sid: str, url: str, header_name: str,
           header_value: Optional[str]) -> None:
    """header_value None keeps the stored credential."""
    with LOCK:
        if header_value is None:
            DB.execute("UPDATE mcp_servers SET url=?, header_name=? WHERE id=?",
                       (url, header_name, sid))
        else:
            DB.execute("UPDATE mcp_servers SET url=?, header_name=?, "
                       "header_value=? WHERE id=?",
                       (url, header_name, header_value, sid))
        DB.commit()


def delete(user_id: str, sid: str) -> bool:
    with LOCK:
        cur = DB.execute("DELETE FROM mcp_servers WHERE id=? AND user_id=?",
                         (sid, user_id))
        DB.commit()
        return cur.rowcount == 1


def save_discovery(sid: str, tools: Optional[List[Dict[str, Any]]],
                   error: str) -> None:
    """Store a refresh. Tools seen before keep their enabled flag; a tool
    that is new starts enabled only if the server says it only reads --
    anything that can change things is the owner's call, not ours."""
    with LOCK:
        r = DB.execute("SELECT tools FROM mcp_servers WHERE id=?", (sid,)).fetchone()
        if not r:
            return
        if tools is None:
            DB.execute("UPDATE mcp_servers SET last_error=? WHERE id=?",
                       (error[:300], sid))
            DB.commit()
            return
        try:
            old = {t["key"]: t for t in json.loads(r["tools"] or "[]")}
        except ValueError:
            old = {}
        merged, seen = [], set()
        for t in tools:
            key = tool_key(t["name"])
            if key in seen:
                continue
            seen.add(key)
            prev = old.get(key)
            merged.append({"key": key, "name": t["name"],
                           "description": t.get("description", ""),
                           "schema": t.get("schema") or {},
                           "read_only": bool(t.get("read_only")),
                           "enabled": bool(prev["enabled"]) if prev
                           else bool(t.get("read_only"))})
        DB.execute("UPDATE mcp_servers SET tools=?, refreshed=?, last_error='' "
                   "WHERE id=?", (json.dumps(merged, ensure_ascii=False),
                                  time.time(), sid))
        DB.commit()


def set_enabled(sid: str, keys: List[str]) -> None:
    with LOCK:
        r = DB.execute("SELECT tools FROM mcp_servers WHERE id=?", (sid,)).fetchone()
        if not r:
            return
        want = set(keys)
        tools = json.loads(r["tools"] or "[]")
        for t in tools:
            t["enabled"] = t["key"] in want
        DB.execute("UPDATE mcp_servers SET tools=? WHERE id=?",
                   (json.dumps(tools, ensure_ascii=False), sid))
        DB.commit()


def delete_for_user(user_id: str) -> None:
    with LOCK:
        DB.execute("DELETE FROM mcp_servers WHERE user_id=?", (user_id,))
        DB.commit()
