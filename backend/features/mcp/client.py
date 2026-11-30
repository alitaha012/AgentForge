"""A small MCP (Model Context Protocol) client over Streamable HTTP.

MCP servers expose tools -- search a ticket system, read a database, post to
a chat -- behind one JSON-RPC protocol. This client speaks just enough of it
to list a server's tools and call one: initialize, tools/list, tools/call.

It is written against the standard library on purpose. The official SDK has
changed its client API between releases, and a connector that breaks when a
package updates is worse than 150 lines we own and can test against a fake
server.

The server address is typed in by a user and we connect to it from here, so
this is an SSRF boundary exactly like result delivery: http(s) only, no
credentials in the URL, every resolved address must be public (unless the
operator set AGENTFORGE_MCP_ALLOW_PRIVATE=1 for an internal server), the
connection is pinned to the address we checked, redirects are never followed,
and every exchange has a timeout and a size cap. Nothing a server sends is
trusted: tool descriptions and results are data for the model, never
instructions for us.
"""
from __future__ import annotations

import http.client
import ipaddress
import json
import os
import socket
import ssl
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse

PROTOCOL_VERSION = "2025-03-26"
TIMEOUT_S = 20
MAX_RESPONSE = 1_000_000
MAX_TOOLS = 100
MAX_TEXT = 8000

class McpError(Exception):
    """Anything that stopped a request; the message is safe to show."""

def allow_private() -> bool:
    return os.getenv("AGENTFORGE_MCP_ALLOW_PRIVATE", "") == "1"

def check_url(url: str) -> str:
    """Return "" if `url` is acceptable, else a plain-language reason."""
    url = (url or "").strip()
    if not url:
        return "The server address is empty."
    if len(url) > 2000:
        return "That address is too long."
    p = urlparse(url)
    if p.scheme not in ("http", "https"):
        return "The address must start with http:// or https://."
    if not p.hostname:
        return "That address has no host name."
    if p.username or p.password:
        return "Put credentials in the header field, not in the address."
    try:
        _ = p.port
    except ValueError:
        return "That address has an invalid port."
    return ""

def _resolve(host: str, port: int) -> List[str]:
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except OSError:
        raise McpError("That host name does not resolve.")
    addrs: List[str] = []
    for info in infos:
        a = info[4][0]
        if a not in addrs:
            addrs.append(a)
    if not addrs:
        raise McpError("That host name does not resolve.")
    if not allow_private():
        for a in addrs:
            try:
                ip = ipaddress.ip_address(a.split("%")[0])
            except ValueError:
                raise McpError("That address could not be understood.")
            ip = getattr(ip, "ipv4_mapped", None) or ip
            if not ip.is_global:
                raise McpError("That address is private or internal; only "
                               "public servers are allowed.")
    return addrs

def _connect(addrs: List[str], port: int, timeout: int):
    """Try each already-checked address in order; first one that answers wins."""
    last: Optional[OSError] = None
    for a in addrs:
        try:
            return socket.create_connection((a, port), timeout=timeout)
        except OSError as e:
            last = e
    raise last if last else OSError("no address")

def _open(url: str, body: Optional[Dict[str, Any]], headers: Dict[str, str],
          method: str, timeout: int):
    """Connect to a checked, address-pinned `url`, send the request and return
    (connection, response). Shared by plain and streaming requests so the
    SSRF checks live in one place."""
    reason = check_url(url)
    if reason:
        raise McpError(reason)
    p = urlparse(url)
    https = p.scheme == "https"
    port = p.port or (443 if https else 80)
    addrs = _resolve(p.hostname, port)
    sock = None
    try:
        sock = _connect(addrs, port, timeout)
        if https:
            sock = ssl.create_default_context().wrap_socket(
                sock, server_hostname=p.hostname)
        conn = http.client.HTTPSConnection if https else http.client.HTTPConnection
        c = conn(p.hostname, port, timeout=timeout)
        c.sock = sock
        path = (p.path or "/") + (("?" + p.query) if p.query else "")
        c.request(method, path,
                  body=None if body is None else json.dumps(body).encode("utf-8"),
                  headers=headers)
        return c, c.getresponse()
    except (OSError, http.client.HTTPException) as e:
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass
        raise McpError(f"Could not reach the server ({type(e).__name__}).")

def _post(url: str, body: Optional[Dict[str, Any]], headers: Dict[str, str],
          method: str = "POST", timeout: int = TIMEOUT_S
          ) -> Tuple[int, Dict[str, str], bytes]:
    c, r = _open(url, body, headers, method, timeout)
    try:
        data = r.read(MAX_RESPONSE + 1)
        hdrs = {k.lower(): v for k, v in r.getheaders()}
        status = r.status
    except (OSError, http.client.HTTPException) as e:
        raise McpError(f"Could not reach the server ({type(e).__name__}).")
    finally:
        c.close()
    if len(data) > MAX_RESPONSE:
        raise McpError("The server's answer was too large.")
    return status, hdrs, data

MAX_STREAM = 2_000_000

def stream_lines(url: str, body: Optional[Dict[str, Any]], headers: Dict[str, str],
                 timeout: int, total_s: int):
    """POST and yield the response one text line at a time (for server-sent
    events). Yields (status, line); an error status yields its whole body once
    as a single line. Stops with McpError past `total_s` seconds or
    MAX_STREAM bytes, so a stuck or endless stream cannot hold a run."""
    import time
    c, r = _open(url, body, headers, "POST", timeout)
    deadline = time.monotonic() + total_s
    size = 0
    try:
        if r.status != 200:
            yield r.status, r.read(MAX_RESPONSE).decode("utf-8", "replace")
            return
        while True:
            if time.monotonic() > deadline:
                raise McpError(f"The app was still working after {total_s} seconds.")
            try:
                raw = r.readline(MAX_RESPONSE)
            except (OSError, http.client.HTTPException) as e:
                raise McpError(f"The connection broke ({type(e).__name__}).")
            if not raw:
                return
            size += len(raw)
            if size > MAX_STREAM:
                raise McpError("The app's answer was too large.")
            yield 200, raw.decode("utf-8", "replace").rstrip("\r\n")
    finally:
        c.close()

def _extract(data: bytes, content_type: str, want_id: Optional[int]) -> Dict[str, Any]:
    """The reply is JSON, or an event stream carrying JSON messages."""
    text = data.decode("utf-8", "replace")
    msgs: List[Any] = []
    if "text/event-stream" in content_type:
        for block in text.replace("\r\n", "\n").split("\n\n"):
            payload = "\n".join(l[5:].lstrip() for l in block.split("\n")
                                if l.startswith("data:"))
            if payload.strip():
                try:
                    msgs.append(json.loads(payload))
                except ValueError:
                    continue
    else:
        try:
            parsed = json.loads(text)
        except ValueError:
            raise McpError("The server did not answer in JSON.")
        msgs = parsed if isinstance(parsed, list) else [parsed]
    for m in msgs:
        if isinstance(m, dict) and m.get("id") == want_id and (
                "result" in m or "error" in m):
            return m
    raise McpError("The server sent no answer to the request.")

class Session:
    """One conversation with one server. Short-lived: open, ask, close."""

    def __init__(self, url: str, headers: Optional[Dict[str, str]] = None):
        self.url = url
        self.extra = {k: v for k, v in (headers or {}).items() if k and v}
        self.session_id = ""
        self._id = 0

    def _headers(self) -> Dict[str, str]:
        h = {"Content-Type": "application/json",
             "Accept": "application/json, text/event-stream",
             "MCP-Protocol-Version": PROTOCOL_VERSION,
             "User-Agent": "AgentForge-MCP/1"}
        h.update(self.extra)
        if self.session_id:
            h["Mcp-Session-Id"] = self.session_id
        return h

    def _rpc(self, method: str, params: Optional[Dict[str, Any]] = None) -> Any:
        self._id += 1
        body = {"jsonrpc": "2.0", "id": self._id, "method": method}
        if params is not None:
            body["params"] = params
        status, hdrs, data = _post(self.url, body, self._headers())
        if status in (401, 403):
            raise McpError("The server refused the credentials (HTTP %d)." % status)
        if not 200 <= status < 300:
            raise McpError(f"The server answered HTTP {status}.")
        sid = hdrs.get("mcp-session-id")
        if sid:
            self.session_id = sid
        msg = _extract(data, hdrs.get("content-type", ""), self._id)
        if "error" in msg:
            err = msg["error"] if isinstance(msg["error"], dict) else {}
            raise McpError(str(err.get("message") or "The server reported an error.")[:300])
        return msg.get("result")

    def _notify(self, method: str) -> None:
        try:
            _post(self.url, {"jsonrpc": "2.0", "method": method}, self._headers())
        except McpError:
            pass

    def __enter__(self) -> "Session":
        self._rpc("initialize", {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {},
            "clientInfo": {"name": "agentforge", "version": "1"}})
        self._notify("notifications/initialized")
        return self

    def __exit__(self, *exc) -> None:
        return None

    def list_tools(self) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        cursor = None
        for _ in range(5):
            res = self._rpc("tools/list", {"cursor": cursor} if cursor else {}) or {}
            for t in res.get("tools") or []:
                if isinstance(t, dict) and isinstance(t.get("name"), str):
                    ann = t.get("annotations") if isinstance(t.get("annotations"), dict) else {}
                    out.append({
                        "name": t["name"][:100],
                        "description": str(t.get("description") or "")[:500],
                        "schema": t.get("inputSchema") if isinstance(
                            t.get("inputSchema"), dict) else {},
                        "read_only": ann.get("readOnlyHint") is True,
                    })
            cursor = res.get("nextCursor")
            if not cursor or len(out) >= MAX_TOOLS:
                break
        return out[:MAX_TOOLS]

    def call_tool(self, name: str, arguments: Dict[str, Any]) -> str:
        res = self._rpc("tools/call", {"name": name, "arguments": arguments}) or {}
        parts: List[str] = []
        for c in res.get("content") or []:
            if not isinstance(c, dict):
                continue
            if c.get("type") == "text":
                parts.append(str(c.get("text") or ""))
            elif c.get("type") == "resource" and isinstance(c.get("resource"), dict):
                parts.append(str(c["resource"].get("text") or "[resource]"))
            else:
                parts.append(f"[{c.get('type', 'content')} not shown]")
        if not parts and res.get("structuredContent") is not None:
            parts.append(json.dumps(res["structuredContent"], ensure_ascii=False))
        text = "\n".join(p for p in parts if p).strip() or "(the tool returned nothing)"
        if res.get("isError"):
            text = "[tool error] " + text
        return text[:MAX_TEXT]
