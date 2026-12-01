"""Shared pieces of the command line: the session file, the API client and output helpers."""
from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.request
from http.cookies import SimpleCookie
from pathlib import Path
from typing import Any, Dict, List, Optional

import click

COOKIE = "agentforge_session"
DEFAULT_URL = "http://127.0.0.1:8000"

def state_file() -> Path:
    home = os.environ.get("AGENTFORGE_HOME")
    return (Path(home) if home else Path.home() / ".agentforge") / "session.json"

def load_state() -> Dict[str, str]:
    try:
        return json.loads(state_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}

def save_state(server: str, token: str) -> None:
    f = state_file()
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps({"server": server, "token": token}), encoding="utf-8")
    try:
        os.chmod(f, 0o600)
    except OSError:
        pass

def clear_state() -> None:
    try:
        state_file().unlink()
    except OSError:
        pass

class Api:
    def __init__(self, server: str, token: str = "") -> None:
        self.server = server.rstrip("/")
        self.token = token

    def _req(self, method: str, path: str, body: Optional[dict], timeout: float):
        data = None if body is None else json.dumps(body).encode("utf-8")
        req = urllib.request.Request(self.server + path, data=data, method=method)
        if data is not None:
            req.add_header("Content-Type", "application/json")
        if self.token:
            req.add_header("Cookie", f"{COOKIE}={self.token}")
        try:
            return urllib.request.urlopen(req, timeout=timeout)
        except urllib.error.HTTPError as e:
            detail = ""
            try:
                payload = json.loads(e.read().decode("utf-8") or "{}")
                detail = payload.get("detail", "") if isinstance(payload, dict) else ""
                if isinstance(detail, list):
                    detail = "; ".join(str(d.get("msg", d)) for d in detail)
            except Exception:
                pass
            if e.code == 401:
                raise click.ClickException(
                    "Not signed in. Run: python -m backend.cli login")
            raise click.ClickException(f"{e.code}: {detail or e.reason}")
        except urllib.error.URLError as e:
            raise click.ClickException(
                f"Cannot reach the server at {self.server} ({e.reason}). "
                f"Is uvicorn running? Use --server to point elsewhere.")

    def call(self, method: str, path: str, body: Optional[dict] = None,
             timeout: float = 60) -> Any:
        with self._req(method, path, body, timeout) as r:
            raw = r.read().decode("utf-8")
            try:
                return json.loads(raw) if raw else {}
            except ValueError:
                return {"raw": raw}

    def upload(self, path: str, field: str, filename: str, data: bytes,
               content_type: str = "application/octet-stream",
               timeout: float = 120) -> Any:
        """POST one file as multipart/form-data and return the JSON answer."""
        boundary = "----agentforge" + os.urandom(8).hex()
        safe = filename.replace('"', "").replace("\r", "").replace("\n", "")
        body = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"{field}\"; "
                f"filename=\"{safe}\"\r\nContent-Type: {content_type}\r\n\r\n"
                ).encode() + data + f"\r\n--{boundary}--\r\n".encode()
        req = urllib.request.Request(self.server + path, data=body, method="POST")
        req.add_header("Content-Type", f"multipart/form-data; boundary={boundary}")
        if self.token:
            req.add_header("Cookie", f"{COOKIE}={self.token}")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                raw = r.read().decode("utf-8")
                return json.loads(raw) if raw else {}
        except urllib.error.HTTPError as e:
            detail = ""
            try:
                detail = json.loads(e.read().decode("utf-8") or "{}").get("detail", "")
            except Exception:
                pass
            if e.code == 401:
                raise click.ClickException("Not signed in. Run: python -m backend.cli login")
            raise click.ClickException(f"{e.code}: {detail or e.reason}")
        except urllib.error.URLError as e:
            raise click.ClickException(f"Cannot reach the server at {self.server} ({e.reason}).")

    def login(self, user: str, password: str) -> str:
        with self._req("POST", "/api/auth/login",
                       {"username": user, "password": password}, 30) as r:
            for header in r.headers.get_all("Set-Cookie") or []:
                jar = SimpleCookie()
                jar.load(header)
                if COOKIE in jar:
                    return jar[COOKIE].value
        raise click.ClickException("The server did not return a session.")

    def stream(self, path: str, body: dict):
        """Server-sent events as dicts, until the server ends the stream."""
        with self._req("POST", path, body, 3600) as r:
            for raw in r:
                line = raw.decode("utf-8", "replace").strip()
                if line.startswith("data:"):
                    try:
                        yield json.loads(line[5:].strip())
                    except ValueError:
                        continue

def get_api(ctx: click.Context, need_login: bool = True) -> Api:
    obj = ctx.obj
    state = load_state()
    token = os.environ.get("AGENTFORGE_SESSION") or (
        state.get("token", "") if state.get("server") == obj["server"] else "")
    if need_login and not token:
        raise click.ClickException(
            "Not signed in. Run: python -m backend.cli login")
    return Api(obj["server"], token)

def show_result(ctx: click.Context, data: Any, human) -> None:
    if ctx.obj["json"]:
        click.echo(json.dumps(data, indent=2, ensure_ascii=False))
    else:
        human(data)

def print_table(rows: List[List[str]], head: List[str]) -> None:
    if not rows:
        click.echo("(none)")
        return
    cols = list(zip(*([head] + rows)))
    widths = [max(len(str(c)) for c in col) for col in cols]
    for i, row in enumerate([head] + rows):
        click.echo("  ".join(str(c).ljust(w) for c, w in zip(row, widths)).rstrip())
        if i == 0:
            click.echo("  ".join("-" * w for w in widths))

def format_time(ts: Any) -> str:
    try:
        return time.strftime("%Y-%m-%d %H:%M", time.localtime(float(ts)))
    except (TypeError, ValueError):
        return ""

def resolve_team(api: Api, ref: str) -> str:
    """Accept a team id, an id prefix, or the team's name."""
    teams = api.call("GET", "/api/teams").get("teams", [])
    exact = [t for t in teams if t["id"] == ref]
    if exact:
        return exact[0]["id"]
    named = [t for t in teams if t["name"].lower() == ref.lower()]
    pre = [t for t in teams if t["id"].startswith(ref)]
    found = named or pre
    if len(found) == 1:
        return found[0]["id"]
    if not found:
        raise click.ClickException(f"No team matches '{ref}'. Try: teams list")
    raise click.ClickException(
        f"'{ref}' matches {len(found)} teams; use the id: "
        + ", ".join(f"{t['name']} ({t['id'][:8]})" for t in found))

@click.group(context_settings={"help_option_names": ["-h", "--help"]})
@click.option("--server", envvar="AGENTFORGE_URL", default=DEFAULT_URL,
              show_default=True, help="Address of the AgentForge server.")
@click.option("--json", "as_json", is_flag=True,
              help="Print raw JSON instead of tables.")
@click.pass_context
def cli(ctx: click.Context, server: str, as_json: bool) -> None:
    """Monitor and control your AgentForge teams from the terminal."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    ctx.obj = {"server": server.rstrip("/"), "json": as_json}
