"""A Dify app as a connector.

Dify apps (chat, chatflow, agent, workflow, completion) answer over a small
REST API with one app key each. A Dify connector gives agents one tool, `ask`,
that sends a question to that app and returns its answer, so everything the
platform already does for connector tools applies: the owner switches it on,
grants it per agent, and what comes back is fenced as data.

What the connector does for the user:
  * it reads the app's own input form (`/parameters`) and builds the tool's
    argument schema from it, so agents see the real input names;
  * slow apps (chatflow, agent, workflow) run in streaming mode, which the
    proxy in front of Dify cannot cut off the way it cuts a long blocking call;
  * chat apps return a conversation id the agent can pass back to continue
    the same thread;
  * failures are explained in plain words (wrong key type, unpublished app,
    unreachable host).

The address and key are user-supplied, so every request goes through the same
checked, address-pinned client as MCP servers. A local Dify needs
AGENTFORGE_MCP_ALLOW_PRIVATE=1, exactly like a local MCP server.
"""
from __future__ import annotations

import json
import os
import re
from typing import Any, Dict, List, Tuple

from .client import McpError, _post, stream_lines

TIMEOUT_S = 90
MAX_TEXT = 8000
USER = "agentforge"
CHAT_MODES = ("chat", "advanced-chat", "agent-chat")
STREAM_MODES = ("advanced-chat", "agent-chat", "workflow")
KNOWN_MODES = CHAT_MODES + ("completion", "workflow")
_CONV_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
_TEXT_TYPES = ("text-input", "paragraph")


def total_seconds() -> int:
    """How long a streaming app may run before we stop waiting for it."""
    try:
        n = int(os.getenv("AGENTFORGE_DIFY_TIMEOUT", "240"))
    except ValueError:
        n = 240
    return max(10, min(n, 900))


def _headers(server: Dict[str, Any]) -> Dict[str, str]:
    h = {"Content-Type": "application/json", "Accept": "application/json",
         "User-Agent": "AgentForge-Dify/1"}
    if server.get("header_name") and server.get("header_value"):
        h[server["header_name"]] = server["header_value"]
    return h


def _base(server: Dict[str, Any]) -> str:
    return (server.get("url") or "").rstrip("/")


def _hint(e: McpError) -> McpError:
    """Say what to do about the two failures a self-hosted Dify causes most."""
    msg = str(e)
    if "private or internal" in msg:
        return McpError("That Dify is on a private address. Start AgentForge "
                        "with AGENTFORGE_MCP_ALLOW_PRIVATE=1 to allow it.")
    if msg.startswith("Could not reach"):
        return McpError(msg + " Check that Dify is running and that the address "
                              "is its API address, ending in /v1.")
    return e


def _request(server: Dict[str, Any], method: str, path: str,
             body: Any = None) -> Tuple[int, Dict[str, Any]]:
    try:
        status, _, data = _post(_base(server) + path, body, _headers(server),
                                method=method, timeout=TIMEOUT_S)
    except McpError as e:
        raise _hint(e)
    try:
        parsed = json.loads(data.decode("utf-8", "replace") or "{}")
    except ValueError:
        parsed = {}
    return status, parsed if isinstance(parsed, dict) else {}


_CODES = {
    "app_unavailable": "The Dify app is not available. Publish it and make sure "
                       "its API access is switched on.",
    "provider_not_initialize": "Dify has no working model provider for this app.",
    "provider_quota_exceeded": "The model provider's quota is used up in Dify.",
    "model_currently_not_support": "The app's model is not available in Dify.",
    "conversation_completed": "That conversation is finished; ask again without conversation_id.",
    "conversation_not_exists": "Dify does not know that conversation_id; ask again without it.",
    "not_workflow_app": "This Dify app is not a workflow app.",
    "not_chat_app": "This Dify app is not a chat app.",
    "not_completion_app": "This Dify app is not a completion app.",
}


def _fail(status: int, body: Dict[str, Any]) -> McpError:
    if status in (401, 403):
        return McpError("Dify refused the app key (HTTP %d). Use the app's own "
                        "key (app-...), not a knowledge-base key." % status)
    code = str(body.get("code") or "")
    if code in _CODES:
        return McpError(_CODES[code])
    if status == 404:
        return McpError("Dify has no such address (HTTP 404). The API address "
                        "should end in /v1.")
    if status == 429:
        return McpError("Dify is limiting requests to this app; try again shortly.")
    msg = str(body.get("message") or body.get("error") or "").strip()[:200]
    return McpError(f"Dify answered HTTP {status}" + (f": {msg}" if msg else "."))


# -- the app's own description ---------------------------------------------

def parse_form(parameters: Dict[str, Any]) -> Tuple[List[Dict[str, Any]], List[str]]:
    """Turn Dify's `user_input_form` into [{name, type, label, required, kind,
    options?}] plus the labels of inputs an agent cannot fill (files)."""
    fields: List[Dict[str, Any]] = []
    skipped: List[str] = []
    form = parameters.get("user_input_form") if isinstance(parameters, dict) else None
    for item in form if isinstance(form, list) else []:
        if not isinstance(item, dict) or len(item) != 1:
            continue
        kind, spec = next(iter(item.items()))
        if not isinstance(spec, dict) or not spec.get("variable"):
            continue
        name = str(spec["variable"])[:64]
        label = str(spec.get("label") or name)[:80]
        if kind in _TEXT_TYPES or kind == "select":
            typ = "string"
        elif kind == "number":
            typ = "number"
        elif kind == "checkbox":
            typ = "boolean"
        else:
            skipped.append(label)
            continue
        f: Dict[str, Any] = {"name": name, "type": typ, "label": label,
                             "required": bool(spec.get("required")), "kind": kind}
        if kind == "select" and isinstance(spec.get("options"), list):
            f["options"] = [str(o)[:80] for o in spec["options"][:50]]
        fields.append(f)
    return fields, skipped


def _query_var(fields: List[Dict[str, Any]]) -> str:
    """The input the plain question goes into when the agent gave no inputs."""
    texts = [f for f in fields if f["kind"] in _TEXT_TYPES]
    for f in texts:
        if f["required"]:
            return f["name"]
    return texts[0]["name"] if texts else "query"


def build_schema(mode: str, fields: List[Dict[str, Any]]) -> Dict[str, Any]:
    props: Dict[str, Any] = {
        "query": {"type": "string", "description": "What to ask the app."}}
    if fields:
        inner: Dict[str, Any] = {}
        for f in fields:
            p: Dict[str, Any] = {"type": f["type"], "description": f["label"]}
            if f.get("options"):
                p["enum"] = f["options"]
            inner[f["name"]] = p
        props["inputs"] = {
            "type": "object", "description": "Named inputs of this app.",
            "properties": inner,
            "required": [f["name"] for f in fields if f["required"]]}
    else:
        props["inputs"] = {"type": "object",
                           "description": "Named inputs, for apps that define them (optional)."}
    if mode in CHAT_MODES:
        props["conversation_id"] = {
            "type": "string",
            "description": "To continue an earlier conversation, pass the "
                           "conversation id shown at the end of its answer."}
    # A workflow is driven by its named inputs; the plain question is the fallback.
    return {"type": "object", "properties": props,
            "required": [] if mode == "workflow" else ["query"]}


def describe_app(server: Dict[str, Any]) -> Dict[str, Any]:
    """What the connector learns about the app: name, description, mode, the
    inputs an agent can fill, the ones it cannot, and the tool schema."""
    status, body = _request(server, "GET", "/info")
    if status in (401, 403):
        raise _fail(status, body)
    if status == 200:
        out = {"name": str(body.get("name") or "")[:80],
               "description": str(body.get("description") or "")[:300],
               "mode": str(body.get("mode") or "chat")}
    else:
        # Older Dify versions have no /info: the key is checked through
        # /parameters and the app is treated as a chat app.
        out = {"name": "", "description": "", "mode": "chat"}
    pstatus, params = _request(server, "GET", "/parameters")
    if pstatus != 200:
        if status != 200:
            raise _fail(pstatus, params)
        params = {}
    fields, skipped = parse_form(params)
    out["inputs"] = fields
    out["skipped"] = skipped
    out["streams"] = out["mode"] in STREAM_MODES
    out["schema"] = build_schema(out["mode"], fields)
    return out


def info(server: Dict[str, Any]) -> Dict[str, Any]:
    app = describe_app(server)
    return {k: app[k] for k in ("name", "description", "mode")}


def refresh_tools(server: Dict[str, Any]) -> List[Dict[str, Any]]:
    app = describe_app(server)
    what = app["name"] or "the Dify app"
    desc = f"Ask {what}" + (f": {app['description']}" if app["description"] else ".")
    return [{"name": "ask", "description": desc[:500], "schema": app["schema"],
             "read_only": False}]


def check(server: Dict[str, Any]) -> Dict[str, Any]:
    """For `agentforge dify check`: say whether the address and key work and
    what an agent will be able to send."""
    app = describe_app(server)
    known = app["mode"] in KNOWN_MODES
    inputs = []
    for f in app["inputs"]:
        row = {k: f[k] for k in ("name", "type", "required", "label")}
        if f.get("options"):
            row["options"] = f["options"]
        inputs.append(row)
    return {"ok": known, "name": app["name"], "description": app["description"],
            "mode": app["mode"], "streams": app["streams"], "inputs": inputs,
            "skipped_inputs": app["skipped"],
            "problem": "" if known else
            f"Dify app type '{app['mode']}' is not supported by this connector."}


# -- asking ------------------------------------------------------------------

def _text(value: Any) -> str:
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)


def _outputs_text(outputs: Any) -> str:
    outputs = outputs if isinstance(outputs, dict) else {}
    vals = list(outputs.values())
    return _text(vals[0]) if len(vals) == 1 else _text(outputs)


def _stream(server: Dict[str, Any], path: str,
            body: Dict[str, Any]) -> Tuple[str, str]:
    """Run a streaming call and return (text, conversation_id)."""
    headers = dict(_headers(server))
    headers["Accept"] = "text/event-stream"
    answer: List[str] = []
    outputs_text = ""
    conv = ""
    finished = False
    try:
        for status, line in stream_lines(_base(server) + path, body, headers,
                                         TIMEOUT_S, total_seconds()):
            if status != 200:
                try:
                    err = json.loads(line)
                except ValueError:
                    err = {}
                raise _fail(status, err if isinstance(err, dict) else {})
            if not line.startswith("data:"):
                continue
            try:
                ev = json.loads(line[5:].strip())
            except ValueError:
                continue
            if not isinstance(ev, dict):
                continue
            conv = str(ev.get("conversation_id") or conv)
            kind = ev.get("event")
            if kind in ("message", "agent_message"):
                answer.append(str(ev.get("answer") or ""))
            elif kind == "message_replace":
                answer = [str(ev.get("answer") or "")]
            elif kind == "workflow_finished":
                data = ev.get("data") or {}
                finished = True
                if data.get("status") in ("failed", "stopped"):
                    raise McpError("The Dify workflow %s: %s" % (
                        data.get("status"), str(data.get("error") or "no reason given")[:200]))
                outputs_text = _outputs_text(data.get("outputs"))
            elif kind == "message_end":
                finished = True
            elif kind == "error":
                code = str(ev.get("code") or "")
                raise McpError(_CODES.get(code) or "Dify reported an error: %s" % (
                    str(ev.get("message") or code or "unknown")[:200]))
    except McpError as e:
        raise _hint(e)
    text = "".join(answer).strip() or outputs_text
    if not text and not finished:
        raise McpError("The Dify app ended without an answer.")
    return text, conv


def call(server: Dict[str, Any], args: Dict[str, Any]) -> str:
    query = str(args.get("query") or "").strip()
    inputs = dict(args.get("inputs")) if isinstance(args.get("inputs"), dict) else {}
    app = describe_app(server)
    mode = app["mode"]
    if mode not in KNOWN_MODES:
        raise McpError(f"Dify app type '{mode}' is not supported by this connector.")
    if not query and not (mode == "workflow" and inputs):
        raise McpError("ask needs a query" + (" or inputs." if mode == "workflow" else "."))
    qvar = _query_var(app["inputs"])
    if mode in CHAT_MODES:
        path, body = "/chat-messages", {"inputs": inputs, "query": query}
        conv_in = str(args.get("conversation_id") or "").strip()
        if conv_in:
            if not _CONV_RE.match(conv_in):
                raise McpError("conversation_id is not valid; leave it out to start afresh.")
            body["conversation_id"] = conv_in
    elif mode == "completion":
        if qvar not in inputs and query:
            inputs[qvar] = query
        path, body = "/completion-messages", {"inputs": inputs}
    else:
        if not inputs:
            inputs = {qvar: query}
        path, body = "/workflows/run", {"inputs": inputs}
    body["user"] = USER
    conv = ""
    if mode in STREAM_MODES:
        body["response_mode"] = "streaming"
        text, conv = _stream(server, path, body)
    else:
        body["response_mode"] = "blocking"
        status, out = _request(server, "POST", path, body)
        if status != 200:
            raise _fail(status, out)
        text = _text(out.get("answer") or "")
        conv = str(out.get("conversation_id") or "")
    text = (text.strip() or "(the app returned nothing)")[:MAX_TEXT]
    if mode in CHAT_MODES and conv:
        text += f"\n[conversation_id: {conv}]"
    return text
