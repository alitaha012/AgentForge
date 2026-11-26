"""A Dify app as a connector.

Dify apps (chat, chatflow, workflow, completion) answer over a small REST API
with one app key each. A Dify connector gives agents one tool, `ask`, that
sends a question to that app and returns its answer, so everything the
platform already does for connector tools applies: the owner switches it on,
grants it per agent, and what comes back is fenced as data.

The address and key are user-supplied, so every request goes through the same
checked, address-pinned client as MCP servers. A local Dify needs
AGENTFORGE_MCP_ALLOW_PRIVATE=1, exactly like a local MCP server.
"""
from __future__ import annotations

import json
from typing import Any, Dict, List, Tuple

from .client import McpError, _post

TIMEOUT_S = 90
MAX_TEXT = 8000
USER = "agentforge"
SCHEMA = {
    "type": "object",
    "properties": {
        "query": {"type": "string", "description": "What to ask the app."},
        "inputs": {"type": "object",
                   "description": "Named inputs, for apps that define them (optional)."},
    },
    "required": ["query"],
}


def _headers(server: Dict[str, Any]) -> Dict[str, str]:
    h = {"Content-Type": "application/json", "Accept": "application/json",
         "User-Agent": "AgentForge-Dify/1"}
    if server.get("header_name") and server.get("header_value"):
        h[server["header_name"]] = server["header_value"]
    return h


def _base(server: Dict[str, Any]) -> str:
    return (server.get("url") or "").rstrip("/")


def _request(server: Dict[str, Any], method: str, path: str,
             body: Any = None) -> Tuple[int, Dict[str, Any]]:
    status, _, data = _post(_base(server) + path, body, _headers(server),
                            method=method, timeout=TIMEOUT_S)
    try:
        parsed = json.loads(data.decode("utf-8", "replace") or "{}")
    except ValueError:
        parsed = {}
    return status, parsed if isinstance(parsed, dict) else {}


def _fail(status: int, body: Dict[str, Any]) -> McpError:
    if status in (401, 403):
        return McpError("Dify refused the app key (HTTP %d)." % status)
    msg = str(body.get("message") or body.get("error") or "").strip()[:200]
    return McpError(f"Dify answered HTTP {status}" + (f": {msg}" if msg else "."))


def info(server: Dict[str, Any]) -> Dict[str, Any]:
    """Name, description and mode of the app. Older Dify versions have no
    /info; the key is then checked through /parameters and the app is
    treated as a chat app."""
    status, body = _request(server, "GET", "/info")
    if status == 200:
        return {"name": str(body.get("name") or "")[:80],
                "description": str(body.get("description") or "")[:300],
                "mode": str(body.get("mode") or "chat")}
    if status in (401, 403):
        raise _fail(status, body)
    status, body = _request(server, "GET", "/parameters")
    if status != 200:
        raise _fail(status, body)
    return {"name": "", "description": "", "mode": "chat"}


def refresh_tools(server: Dict[str, Any]) -> List[Dict[str, Any]]:
    app = info(server)
    what = app["name"] or "the Dify app"
    desc = f"Ask {what}" + (f": {app['description']}" if app["description"] else ".")
    return [{"name": "ask", "description": desc[:500], "schema": SCHEMA,
             "read_only": False}]


def _text(value: Any) -> str:
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)


def call(server: Dict[str, Any], args: Dict[str, Any]) -> str:
    query = str(args.get("query") or "").strip()
    if not query:
        raise McpError("ask needs a query.")
    inputs = args.get("inputs") if isinstance(args.get("inputs"), dict) else {}
    mode = info(server)["mode"]
    if mode in ("chat", "advanced-chat"):
        path, body = "/chat-messages", {"inputs": inputs, "query": query}
    elif mode == "completion":
        path, body = "/completion-messages", {"inputs": {"query": query, **inputs}}
    elif mode == "workflow":
        path, body = "/workflows/run", {"inputs": inputs or {"query": query}}
    else:
        raise McpError("This kind of Dify app streams its answers, which is not "
                       "supported yet. Use a chat, chatflow or workflow app.")
    body.update({"response_mode": "blocking", "user": USER})
    status, out = _request(server, "POST", path, body)
    if status != 200:
        raise _fail(status, out)
    if mode == "workflow":
        data = out.get("data") or {}
        if data.get("status") == "failed":
            raise McpError("The Dify workflow failed: " + str(data.get("error") or "")[:200])
        outputs = data.get("outputs") or {}
        vals = list(outputs.values())
        text = _text(vals[0]) if len(vals) == 1 else _text(outputs)
    else:
        text = _text(out.get("answer") or "")
    return (text.strip() or "(the app returned nothing)")[:MAX_TEXT]
