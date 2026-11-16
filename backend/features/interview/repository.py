"""Interview sessions and the spec versions drafted in them."""
from __future__ import annotations

import json
import time
from typing import Any, Dict, List, Optional

from ...core.db import DB, nid


# ---------------------------------------------------------------- sessions
def create_session(user_id: str) -> str:
    sid = nid()
    DB.execute("INSERT INTO sessions (id,created,messages,user_id) VALUES (?,?,?,?)",
               (sid, time.time(), "[]", user_id))
    DB.commit()
    return sid


def session_owner(sid: str) -> Optional[str]:
    row = DB.execute("SELECT user_id FROM sessions WHERE id=?", (sid,)).fetchone()
    return row["user_id"] if row else None


def get_messages(sid: str) -> List[Dict[str, str]]:
    row = DB.execute("SELECT messages FROM sessions WHERE id=?", (sid,)).fetchone()
    return json.loads(row["messages"]) if row else []


def set_messages(sid: str, messages: List[Dict[str, str]]) -> None:
    DB.execute("UPDATE sessions SET messages=? WHERE id=?",
               (json.dumps(messages, ensure_ascii=False), sid))
    DB.commit()


# ---------------------------------------------------------------- specs
def save_spec(sid: str, spec: Dict[str, Any]) -> Dict[str, Any]:
    """Specs are versioned, never overwritten: the draft history is the record
    of what the person asked for and how the design answered it."""
    row = DB.execute("SELECT MAX(version) v FROM specs WHERE session_id=?",
                     (sid,)).fetchone()
    version = (row["v"] or 0) + 1
    spec_id = nid()
    DB.execute("INSERT INTO specs VALUES (?,?,?,?,?)",
               (spec_id, sid, version, json.dumps(spec, ensure_ascii=False),
                time.time()))
    DB.commit()
    return {"spec_id": spec_id, "version": version}


def latest_spec(sid: str) -> Optional[Dict[str, Any]]:
    row = DB.execute(
        "SELECT * FROM specs WHERE session_id=? ORDER BY version DESC LIMIT 1",
        (sid,)).fetchone()
    if not row:
        return None
    return {"spec_id": row["id"], "version": row["version"],
            "spec": json.loads(row["spec"])}
