"""AgentForge command line.

A thin client over the same HTTP API the web page uses, so everything it can
do is checked by the same sign-in, ownership and approval rules. It needs no
extra packages (Click already ships with uvicorn) and talks to a running
server:

    python -m backend.cli login
    python -m backend.cli teams list
    python -m backend.cli run my_team "Brief me on today"
    python -m backend.cli approvals list
    python -m backend.cli runs watch <run-id>

The server defaults to http://127.0.0.1:8000; change it with --server or the
AGENTFORGE_URL variable. The session is kept in ~/.agentforge/session.json
(override the folder with AGENTFORGE_HOME).
"""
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

def _state_file() -> Path:
    home = os.environ.get("AGENTFORGE_HOME")
    return (Path(home) if home else Path.home() / ".agentforge") / "session.json"

def _load_state() -> Dict[str, str]:
    try:
        return json.loads(_state_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}

def _save_state(server: str, token: str) -> None:
    f = _state_file()
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps({"server": server, "token": token}), encoding="utf-8")
    try:
        os.chmod(f, 0o600)
    except OSError:
        pass

def _clear_state() -> None:
    try:
        _state_file().unlink()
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

def _api(ctx: click.Context, need_login: bool = True) -> Api:
    obj = ctx.obj
    state = _load_state()
    token = os.environ.get("AGENTFORGE_SESSION") or (
        state.get("token", "") if state.get("server") == obj["server"] else "")
    if need_login and not token:
        raise click.ClickException(
            "Not signed in. Run: python -m backend.cli login")
    return Api(obj["server"], token)

def _show(ctx: click.Context, data: Any, human) -> None:
    if ctx.obj["json"]:
        click.echo(json.dumps(data, indent=2, ensure_ascii=False))
    else:
        human(data)

def _table(rows: List[List[str]], head: List[str]) -> None:
    if not rows:
        click.echo("(none)")
        return
    cols = list(zip(*([head] + rows)))
    widths = [max(len(str(c)) for c in col) for col in cols]
    for i, row in enumerate([head] + rows):
        click.echo("  ".join(str(c).ljust(w) for c, w in zip(row, widths)).rstrip())
        if i == 0:
            click.echo("  ".join("-" * w for w in widths))

def _stamp(ts: Any) -> str:
    try:
        return time.strftime("%Y-%m-%d %H:%M", time.localtime(float(ts)))
    except (TypeError, ValueError):
        return ""

def _team_id(api: Api, ref: str) -> str:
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

@cli.command()
@click.option("--user", prompt=True)
@click.option("--password", prompt=True, hide_input=True)
@click.pass_context
def login(ctx: click.Context, user: str, password: str) -> None:
    """Sign in and remember the session."""
    api = _api(ctx, need_login=False)
    token = api.login(user, password)
    _save_state(api.server, token)
    click.echo(f"Signed in as {user.strip()} on {api.server}")

@cli.command()
@click.pass_context
def logout(ctx: click.Context) -> None:
    """Sign out and forget the saved session."""
    try:
        _api(ctx).call("POST", "/api/auth/logout")
    except click.ClickException:
        pass
    _clear_state()
    click.echo("Signed out.")

@cli.command()
@click.pass_context
def whoami(ctx: click.Context) -> None:
    """Show who you are signed in as."""
    me = _api(ctx).call("GET", "/api/auth/me")
    _show(ctx, me, lambda d: click.echo(
        f"{d['username']} on {ctx.obj['server']}" if d.get("signed_in")
        else "Not signed in."))

@cli.command()
@click.pass_context
def status(ctx: click.Context) -> None:
    """Show the server's runtime and model status."""
    data = _api(ctx).call("GET", "/api/status")
    _show(ctx, data, lambda d: [click.echo(f"{k}: {v}") for k, v in d.items()
                                if not isinstance(v, (dict, list))])

@cli.group()
def teams() -> None:
    """List, switch, clone and delete teams (companies)."""

@teams.command("list")
@click.pass_context
def teams_list(ctx: click.Context) -> None:
    api = _api(ctx)
    data = api.call("GET", "/api/teams")

    def human(d):
        _table([[t["id"][:8], t["name"],
                 "on" if t.get("active", 1) else "OFF",
                 t.get("role", "owner"), t.get("owner") or "you",
                 _stamp(t.get("created"))]
                for t in d.get("teams", [])],
               ["id", "name", "state", "your role", "owner", "created"])
    _show(ctx, data, human)

@teams.command("on")
@click.argument("team")
@click.pass_context
def teams_on(ctx: click.Context, team: str) -> None:
    """Switch a team on."""
    api = _api(ctx)
    api.call("PATCH", f"/api/teams/{_team_id(api, team)}/active", {"active": True})
    click.echo(f"{team} is on.")

@teams.command("off")
@click.argument("team")
@click.pass_context
def teams_off(ctx: click.Context, team: str) -> None:
    """Switch a team off: no manual runs, schedule or webhook until it is on."""
    api = _api(ctx)
    api.call("PATCH", f"/api/teams/{_team_id(api, team)}/active", {"active": False})
    click.echo(f"{team} is off.")

@teams.command("clone")
@click.argument("team")
@click.argument("new_name")
@click.pass_context
def teams_clone(ctx: click.Context, team: str, new_name: str) -> None:
    """Copy a team's setup under a new name (no files, memory or history)."""
    api = _api(ctx)
    out = api.call("POST", f"/api/teams/{_team_id(api, team)}/clone",
                   {"name": new_name})
    if not out.get("created"):
        msgs = "; ".join(i.get("message", "") for i in out.get("issues", [])
                         if i.get("level") == "error")
        raise click.ClickException(f"Could not clone: {msgs or out}")
    _show(ctx, out, lambda d: click.echo(
        f"Created {new_name} ({d['team_id'][:8]})"))

@teams.command("members")
@click.argument("team")
@click.pass_context
def teams_members(ctx: click.Context, team: str) -> None:
    """Show your role on a team and, if you own it, who it is shared with."""
    api = _api(ctx)
    out = api.call("GET", f"/api/teams/{_team_id(api, team)}/members")

    def human(d):
        click.echo(f"Your role: {d.get('role')}"
                   + (f" (owner: {d['owner']})" if d.get("owner") else ""))
        if "members" in d:
            _table([[m["username"], m["role"], _stamp(m.get("created"))]
                    for m in d["members"]], ["account", "role", "since"])
    _show(ctx, out, human)

@teams.command("share")
@click.argument("team")
@click.argument("username")
@click.option("--role", type=click.Choice(["viewer", "operator"]),
              default="viewer", show_default=True,
              help="viewer reads; operator can also run, cancel and approve.")
@click.pass_context
def teams_share(ctx: click.Context, team: str, username: str, role: str) -> None:
    """Give another account access to a team you own."""
    api = _api(ctx)
    api.call("PUT", f"/api/teams/{_team_id(api, team)}/members/{username}",
             {"role": role})
    click.echo(f"{username} can now {'run and approve on' if role == 'operator' else 'view'} {team}.")

@teams.command("unshare")
@click.argument("team")
@click.argument("username")
@click.pass_context
def teams_unshare(ctx: click.Context, team: str, username: str) -> None:
    """Remove someone's access (or leave a team shared with you)."""
    api = _api(ctx)
    api.call("DELETE", f"/api/teams/{_team_id(api, team)}/members/{username}")
    click.echo(f"{username} no longer has access to {team}.")

@teams.command("project")
@click.argument("team")
@click.argument("name", default="")
@click.pass_context
def teams_project(ctx: click.Context, team: str, name: str) -> None:
    """Put a team in a project so it shares that project's memory (no name clears it)."""
    api = _api(ctx)
    out = api.call("PUT", f"/api/teams/{_team_id(api, team)}/project",
                   {"project": name})
    click.echo(f"{team} is in project '{out['project']}'." if out["project"]
               else f"{team} is not in a project.")

@teams.command("workflow")
@click.argument("team")
@click.argument("mode", required=False, type=click.Choice(["auto", "sequential", "parallel"]))
@click.pass_context
def teams_workflow(ctx: click.Context, team: str, mode: str) -> None:
    """Show or set how the supervisor sends work out: auto, sequential or parallel."""
    api = _api(ctx)
    tid = _team_id(api, team)
    out = (api.call("PUT", f"/api/teams/{tid}/workflow", {"workflow": mode}) if mode
           else api.call("GET", f"/api/teams/{tid}/workflow"))
    click.echo(f"{team} workflow: {out['workflow']}")

@teams.command("learning")
@click.argument("team")
@click.argument("mode", required=False, type=click.Choice(["auto", "review"]))
@click.pass_context
def teams_learning(ctx: click.Context, team: str, mode: str) -> None:
    """Show or set whether feedback is used right away (auto) or waits for you (review)."""
    api = _api(ctx)
    tid = _team_id(api, team)
    out = (api.call("PUT", f"/api/teams/{tid}/learning", {"mode": mode}) if mode
           else api.call("GET", f"/api/teams/{tid}/learning"))
    click.echo(f"{team} learning: {out['mode']} ({out['pending']} waiting for review)")
    for l in out["lessons"]:
        click.echo(f"  {l['run_id']}  {l['status']:<8} {'+' if l['rating'] > 0 else '-'} {l['comment']}")

@teams.command("lesson")
@click.argument("team")
@click.argument("run_id")
@click.argument("decision", type=click.Choice(["approve", "reject"]))
@click.pass_context
def teams_lesson(ctx: click.Context, team: str, run_id: str, decision: str) -> None:
    """Approve or reject one piece of feedback so the team may (or may not) learn from it."""
    api = _api(ctx)
    status = "approved" if decision == "approve" else "rejected"
    out = api.call("PATCH", f"/api/teams/{_team_id(api, team)}/lessons/{run_id}",
                   {"status": status})
    click.echo(f"{run_id}: {out['lesson']['status']} ({out['pending']} still waiting)")

@teams.command("delete")
@click.argument("team")
@click.option("--yes", is_flag=True, help="Do not ask first.")
@click.pass_context
def teams_delete(ctx: click.Context, team: str, yes: bool) -> None:
    """Delete a team with its runs, memory and files. This cannot be undone."""
    api = _api(ctx)
    tid = _team_id(api, team)
    if not yes:
        click.confirm(f"Delete '{team}' and everything in it?", abort=True)
    out = api.call("DELETE", f"/api/teams/{tid}")
    click.echo(f"Deleted {out.get('deleted', team)}.")

@cli.group()
def agents() -> None:
    """List, edit, clone and switch agents inside a team."""

def _agent_rows(spec: Dict[str, Any]) -> List[List[str]]:
    rows = []
    main = spec.get("main_agent", {})
    rows.append([main.get("name", "supervisor"), "supervisor", "on", "", ""])
    for a in spec.get("sub_agents", []):
        rows.append([a["name"], a.get("role", "")[:48],
                     "on" if a.get("active", True) else "OFF",
                     a.get("model") or a.get("model_tier", ""),
                     ", ".join(a.get("manages", []))])
    return rows

@agents.command("list")
@click.argument("team")
@click.pass_context
def agents_list(ctx: click.Context, team: str) -> None:
    api = _api(ctx)
    detail = api.call("GET", f"/api/teams/{_team_id(api, team)}")
    _show(ctx, detail.get("spec", {}), lambda s: _table(
        _agent_rows(s), ["agent", "role", "state", "model", "leads"]))

def _patch_agent(ctx, team, agent, body, done):
    api = _api(ctx)
    api.call("PATCH", f"/api/teams/{_team_id(api, team)}/agents/{agent}", body)
    click.echo(done)

@agents.command("on")
@click.argument("team")
@click.argument("agent")
@click.pass_context
def agents_on(ctx, team, agent):
    """Let an agent take work again."""
    _patch_agent(ctx, team, agent, {"active": True}, f"{agent} is on.")

@agents.command("off")
@click.argument("team")
@click.argument("agent")
@click.pass_context
def agents_off(ctx, team, agent):
    """Stop giving an agent work, keeping its settings and files."""
    _patch_agent(ctx, team, agent, {"active": False}, f"{agent} is off.")

@agents.command("clone")
@click.argument("team")
@click.argument("agent")
@click.option("--name", default="", help="Name for the copy.")
@click.pass_context
def agents_clone(ctx, team, agent, name):
    """Add a copy of an agent to the same team."""
    api = _api(ctx)
    out = api.call("POST",
                   f"/api/teams/{_team_id(api, team)}/agents/{agent}/clone",
                   {"name": name})
    click.echo(f"Cloned {agent} as {out.get('cloned')}.")

@agents.command("edit")
@click.argument("team")
@click.argument("agent")
@click.option("--role")
@click.option("--prompt", "system_prompt", help="New system prompt.")
@click.option("--nickname")
@click.option("--department", help="Which part of the company, e.g. Sales.")
@click.option("--personality")
@click.option("--model")
@click.option("--provider")
@click.option("--tier", "model_tier", type=click.Choice(["cheap", "capable"]))
@click.option("--reasoning")
@click.option("--toolsets", help="Comma-separated list; replaces the current one.")
@click.option("--skills", help="Comma-separated list; replaces the current one.")
@click.pass_context
def agents_edit(ctx, team, agent, toolsets, skills, **fields):
    """Change an agent's role, prompt, model or tools."""
    body = {k: v for k, v in fields.items() if v is not None}
    if toolsets is not None:
        body["toolsets"] = [t.strip() for t in toolsets.split(",") if t.strip()]
    if skills is not None:
        body["skills"] = [t.strip() for t in skills.split(",") if t.strip()]
    if not body:
        raise click.ClickException("Nothing to change. See: agents edit --help")
    _patch_agent(ctx, team, agent, body, f"Updated {agent}.")

@agents.command("delete")
@click.argument("team")
@click.argument("agent")
@click.option("--yes", is_flag=True)
@click.pass_context
def agents_delete(ctx, team, agent, yes):
    """Remove an agent for good (use 'off' to just pause it)."""
    api = _api(ctx)
    tid = _team_id(api, team)
    if not yes:
        click.confirm(f"Delete agent '{agent}'?", abort=True)
    api.call("DELETE", f"/api/teams/{tid}/agents/{agent}")
    click.echo(f"Deleted {agent}.")

def _print_event(ev: Dict[str, Any]) -> None:
    kind, agent, text = ev.get("kind", ""), ev.get("agent", ""), ev.get("text", "")
    if kind in ("run_started", "approval_waiting"):
        return
    who = f" {agent}" if agent else ""
    if kind == "delegate":
        click.echo(f"[delegate]{who} -> {ev.get('to', '')}: {text[:200]}")
    elif kind == "final":
        click.echo(f"\n[final]{who}\n{text}")
    elif kind == "thinking":
        click.echo(f"[thinking]{who} {text}")
    else:
        click.echo(f"[{kind}]{who} {text[:300]}".rstrip())

@cli.command()
@click.argument("team")
@click.argument("message")
@click.option("--yes", "-y", is_flag=True,
              help="Approve every approval request automatically.")
@click.pass_context
def run(ctx: click.Context, team: str, message: str, yes: bool) -> None:
    """Run a team on a request and stream what happens."""
    api = _api(ctx)
    tid = _team_id(api, team)
    run_id = ""
    try:
        for ev in api.stream(f"/api/teams/{tid}/run", {"message": message}):
            if ev.get("kind") == "run_started":
                run_id = ev.get("run_id", "")
                if not ctx.obj["json"]:
                    click.echo(f"run {run_id}")
            if ctx.obj["json"]:
                click.echo(json.dumps(ev, ensure_ascii=False))
            else:
                _print_event(ev)
            if ev.get("kind") == "approval_requested":
                aid = ev.get("approval_id", "")
                ok = yes or (sys.stdin.isatty() and click.confirm(
                    f"  {ev.get('agent')} wants to run. Approve?", default=False))
                if yes or sys.stdin.isatty():
                    api.call("POST", f"/api/approvals/{aid}/decide",
                             {"approve": bool(ok)})
                    click.echo("  approved" if ok else "  rejected")
                else:
                    click.echo(f"  waiting for approval {aid}: "
                               f"python -m backend.cli approvals approve {aid}")
    except KeyboardInterrupt:
        if run_id:
            try:
                api.call("POST", f"/api/runs/{run_id}/cancel")
                click.echo("\nCancelled.")
            except click.ClickException:
                pass
        raise SystemExit(130)

@cli.group()
def runs() -> None:
    """Look at, follow and cancel runs."""

@runs.command("list")
@click.pass_context
def runs_list(ctx: click.Context) -> None:
    data = _api(ctx).call("GET", "/api/runs")

    def human(d):
        _table([[r["id"][:8], (r.get("team_name") or "")[:20],
                 r.get("status", ""), _stamp(r.get("created")),
                 str(r.get("agent_calls", 0)),
                 f"${r.get('estimated_cost_usd') or 0:.3f}",
                 (r.get("message") or "")[:40]]
                for r in d.get("runs", [])],
               ["id", "team", "status", "started", "calls", "cost", "request"])
    _show(ctx, data, human)

def _run_id(api: Api, ref: str) -> str:
    runs_ = api.call("GET", "/api/runs").get("runs", [])
    hit = [r for r in runs_ if r["id"] == ref] or \
          [r for r in runs_ if r["id"].startswith(ref)]
    if len(hit) == 1:
        return hit[0]["id"]
    raise click.ClickException(
        f"No single run matches '{ref}'. Try: runs list")

@runs.command("trace")
@click.argument("run_id")
@click.pass_context
def runs_trace(ctx: click.Context, run_id: str) -> None:
    """Print everything that happened in a run."""
    api = _api(ctx)
    data = api.call("GET", f"/api/runs/{_run_id(api, run_id)}/trace")

    def human(d):
        for row in d.get("trace", []):
            _print_event({"kind": row["kind"], "agent": row["agent"],
                          "text": row["detail"]})
    _show(ctx, data, human)

@runs.command("watch")
@click.argument("run_id")
@click.option("--every", default=2.0, show_default=True, help="Seconds between checks.")
@click.pass_context
def runs_watch(ctx: click.Context, run_id: str, every: float) -> None:
    """Follow a run live until it finishes."""
    api = _api(ctx)
    rid = _run_id(api, run_id)
    seen = 0
    try:
        while True:
            rows = api.call("GET", f"/api/runs/{rid}/trace").get("trace", [])
            for row in rows[seen:]:
                _print_event({"kind": row["kind"], "agent": row["agent"],
                              "text": row["detail"]})
            seen = len(rows)
            current = next((r for r in api.call("GET", "/api/runs").get("runs", [])
                            if r["id"] == rid), {})
            if current.get("status") != "running":
                click.echo(f"\nRun {current.get('status', 'finished')}.")
                return
            time.sleep(every)
    except KeyboardInterrupt:
        raise SystemExit(130)

@runs.command("cancel")
@click.argument("run_id")
@click.pass_context
def runs_cancel(ctx: click.Context, run_id: str) -> None:
    """Stop a running run."""
    api = _api(ctx)
    out = api.call("POST", f"/api/runs/{_run_id(api, run_id)}/cancel")
    click.echo("Cancelled." if out.get("ok") else out.get("detail", "Not running."))

@runs.command("rate")
@click.argument("run_id")
@click.argument("verdict", type=click.Choice(["good", "bad"]))
@click.option("--comment", "-c", default="", help="What was right or wrong; the team reads it next run.")
@click.pass_context
def runs_rate(ctx: click.Context, run_id: str, verdict: str, comment: str) -> None:
    """Tell the team whether a run was good."""
    api = _api(ctx)
    api.call("POST", f"/api/runs/{_run_id(api, run_id)}/feedback",
             {"rating": 1 if verdict == "good" else -1, "comment": comment})
    click.echo("Thanks. The team will see this on its next run.")

@cli.command()
@click.argument("team")
@click.pass_context
def org(ctx: click.Context, team: str) -> None:
    """Show the company as an org chart, grouped by department."""
    api = _api(ctx)
    chart = api.call("GET", f"/api/teams/{_team_id(api, team)}/org")

    def human(d):
        def walk(n, prefix="", last=True, top=True):
            mark = "" if top else ("└─ " if last else "├─ ")
            who = n.get("nickname") or n["name"]
            off = "" if n.get("active", True) else " (off)"
            click.echo(f"{prefix}{mark}{who}{off} [{n['department']}] {n['role'][:60]}")
            kids = n.get("children", [])
            for i, k in enumerate(kids):
                walk(k, prefix + ("" if top else ("   " if last else "│  ")),
                     i == len(kids) - 1, False)
        walk(d["root"])
        click.echo("")
        _table([[x["name"], ", ".join(x["agents"])] for x in d["departments"]],
               ["department", "agents"])
    _show(ctx, chart, human)

from urllib.parse import quote as _q

def _mem_base(api: Api, scope: str, team: str, project: str) -> str:
    if scope == "user":
        return "/api/memory/user"
    if scope == "project":
        if not project:
            raise click.ClickException("Say which project: --project NAME")
        return f"/api/projects/{_q(project)}/memory"
    if not team:
        raise click.ClickException("Say which team: --team NAME")
    return f"/api/teams/{_team_id(api, team)}/memory"

_SCOPE_OPTS = [
    click.option("--scope", type=click.Choice(["team", "user", "project"]),
                 default="team", show_default=True,
                 help="team: this team only. user: you, in every team. "
                      "project: every team in a project."),
    click.option("--team", default="", help="For --scope team."),
    click.option("--project", default="", help="For --scope project."),
]

def _scoped(fn):
    for o in reversed(_SCOPE_OPTS):
        fn = o(fn)
    return fn

@cli.group()
def memory() -> None:
    """Notes the agents keep: per team, per person, or per project."""

@memory.command("list")
@_scoped
@click.pass_context
def memory_list(ctx, scope, team, project):
    api = _api(ctx)
    data = api.call("GET", _mem_base(api, scope, team, project))

    def human(d):
        if not d.get("enabled", True):
            click.echo("(memory is switched off for this scope)")
        _table([[n["id"][:8], n["source"], n["text"]] for n in d["notes"]],
               ["id", "by", "note"])
    _show(ctx, data, human)

@memory.command("add")
@click.argument("text")
@_scoped
@click.pass_context
def memory_add(ctx, text, scope, team, project):
    api = _api(ctx)
    out = api.call("POST", _mem_base(api, scope, team, project), {"text": text})
    click.echo(f"Remembered ({scope}): {out['note']['text']}")

@memory.command("remove")
@click.argument("note_id")
@_scoped
@click.pass_context
def memory_remove(ctx, note_id, scope, team, project):
    api = _api(ctx)
    base = _mem_base(api, scope, team, project)
    notes = api.call("GET", base).get("notes", [])
    found = [n for n in notes if n["id"].startswith(note_id)]
    if len(found) != 1:
        raise click.ClickException(f"No single note matches '{note_id}'.")
    api.call("DELETE", f"{base}/{found[0]['id']}")
    click.echo("Removed.")

@cli.group()
def models() -> None:
    """Which model each agent runs on, and what it costs."""

def _price(v):
    return "?" if v is None else f"${v:g}"

@models.command("list")
@click.pass_context
def models_list(ctx: click.Context) -> None:
    """The model catalogue: quality, price per million tokens, and what is switched on."""
    api = _api(ctx)
    data = api.call("GET", "/api/models")

    def human(d):
        _table([[("on" if m["enabled"] else "off"), m["provider"] or "-", m["model"],
                 m["quality"], f"{_price(m['price_in'])} / {_price(m['price_out'])}"
                 + (" ~" if m.get("estimated") else "")]
                for m in d["models"]],
               ["state", "provider", "model", "quality", "$ in / out per M tokens"])
        click.echo("\n~ = price not confirmed; an admin can correct it with: models set")
    _show(ctx, data, human)

@models.command("plan")
@click.argument("team")
@click.pass_context
def models_plan(ctx: click.Context, team: str) -> None:
    """Which model each agent would run on, why, and a rough cost per run."""
    api = _api(ctx)
    data = api.call("GET", f"/api/teams/{_team_id(api, team)}/models")

    def human(d):
        click.echo(f"Policy: {d['policy']}")
        _table([[a["agent"], a["needs"],
                 (f"{a['provider']}/{a['model']}".strip("/") or "server default"),
                 "-" if a["est_run_cost"] is None else f"${a['est_run_cost']:.4f}",
                 a["why"]] for a in d["agents"]],
               ["agent", "needs", "model", "~per run", "why"])
        click.echo(f"\nAbout ${d['est_run_cost']:.4f} per run. {d['note']}")
    _show(ctx, data, human)

@models.command("policy")
@click.argument("team")
@click.argument("policy", type=click.Choice(["manual", "cheapest", "balanced", "best"]))
@click.pass_context
def models_policy(ctx: click.Context, team: str, policy: str) -> None:
    """How a team's models are chosen: manual, cheapest, balanced or best."""
    api = _api(ctx)
    api.call("PUT", f"/api/teams/{_team_id(api, team)}/models", {"policy": policy})
    click.echo(f"{team} now chooses models: {policy}.")

@models.command("set")
@click.argument("model")
@click.option("--provider", default="", help="e.g. anthropic, ollama.")
@click.option("--label")
@click.option("--price-in", type=float, help="USD per million input tokens.")
@click.option("--price-out", type=float, help="USD per million output tokens.")
@click.option("--quality", type=click.IntRange(1, 5))
@click.option("--enable/--disable", default=None, help="Let the router pick it (admin).")
@click.pass_context
def models_set(ctx, model, provider, label, price_in, price_out, quality, enable):
    """Add or correct a catalogue entry, or switch it on or off (admins only)."""
    body = {"model": model, "provider": provider}
    for k, v in (("label", label), ("price_in", price_in), ("price_out", price_out),
                 ("quality", quality), ("enabled", enable)):
        if v is not None:
            body[k] = v
    if len(body) == 2:
        raise click.ClickException("Nothing to change. See: models set --help")
    api = _api(ctx)
    out = api.call("PUT", "/api/models", body)["model"]
    click.echo(f"{out['model']}: quality {out['quality']}, "
               f"{_price(out['price_in'])} / {_price(out['price_out'])}, "
               f"{'on' if out['enabled'] else 'off'}.")

@models.command("reset")
@click.argument("model")
@click.option("--provider", default="")
@click.pass_context
def models_reset(ctx, model, provider):
    """Undo admin changes to a catalogue entry (admins only)."""
    api = _api(ctx)
    api.call("DELETE", f"/api/models?provider={_q(provider)}&model={_q(model)}")
    click.echo("Back to the built-in entry." )

@cli.group()
def telegram() -> None:
    """Talk to a team from Telegram."""

@telegram.command("status")
@click.argument("team")
@click.pass_context
def telegram_status(ctx: click.Context, team: str) -> None:
    """Whether a bot is connected, and which chats are paired."""
    api = _api(ctx)
    data = api.call("GET", f"/api/teams/{_team_id(api, team)}/telegram")

    def human(d):
        if not d["configured"]:
            click.echo("No bot connected. Use: telegram connect TEAM --token ...")
            return
        click.echo(f"Bot @{d['bot']} - {'on' if d['enabled'] else 'off'}"
                   + (f" - last error: {d['error']}" if d["error"] else ""))
        _table([[c["id"], c["name"]] for c in d["chats"]], ["chat", "name"])
        if d["pairing"]:
            click.echo("A pairing code is waiting to be used.")
    _show(ctx, data, human)

@telegram.command("connect")
@click.argument("team")
@click.option("--token", required=True, help="Bot token from @BotFather.")
@click.pass_context
def telegram_connect(ctx: click.Context, team: str, token: str) -> None:
    """Connect a bot to a team (replaces any bot already connected)."""
    api = _api(ctx)
    d = api.call("PUT", f"/api/teams/{_team_id(api, team)}/telegram", {"token": token})
    click.echo(f"Connected @{d['bot']}. Next: telegram pair {team}")

@telegram.command("pair")
@click.argument("team")
@click.pass_context
def telegram_pair(ctx: click.Context, team: str) -> None:
    """Make a one-time code; send '/start CODE' to the bot to link a chat."""
    api = _api(ctx)
    d = api.call("POST", f"/api/teams/{_team_id(api, team)}/telegram/pair")
    click.echo(f"Open @{d['bot']} in Telegram and send:  /start {d['code']}")
    click.echo(f"The code works once, for {d['expires_in'] // 60} minutes.")

@telegram.command("unlink")
@click.argument("team")
@click.argument("chat", type=int)
@click.pass_context
def telegram_unlink(ctx: click.Context, team: str, chat: int) -> None:
    """Remove one paired chat."""
    api = _api(ctx)
    api.call("DELETE", f"/api/teams/{_team_id(api, team)}/telegram/chats/{chat}")
    click.echo("Unlinked.")

@telegram.command("off")
@click.argument("team")
@click.pass_context
def telegram_off(ctx: click.Context, team: str) -> None:
    """Stop listening, keeping the bot and its paired chats."""
    api = _api(ctx)
    api.call("POST", f"/api/teams/{_team_id(api, team)}/telegram/disable")
    click.echo("Telegram is off for this team.")

@telegram.command("disconnect")
@click.argument("team")
@click.pass_context
def telegram_disconnect(ctx: click.Context, team: str) -> None:
    """Forget the bot token and every paired chat."""
    api = _api(ctx)
    api.call("DELETE", f"/api/teams/{_team_id(api, team)}/telegram")
    click.echo("Disconnected.")

@cli.group()
def messenger() -> None:
    """Talk to a team from Facebook Messenger (Meta Messenger Platform)."""

@messenger.command("status")
@click.argument("team")
@click.pass_context
def messenger_status(ctx: click.Context, team: str) -> None:
    """Whether a Page is connected, who is linked, and the webhook address."""
    api = _api(ctx)
    data = api.call("GET", f"/api/teams/{_team_id(api, team)}/messenger")

    def human(d):
        if not d["configured"]:
            click.echo("No Page connected. Use: messenger connect TEAM --token ... --app-secret ...")
            return
        click.echo(f"Page {d['page']} - {'on' if d['enabled'] else 'off'}"
                   + (f" - last error: {d['error']}" if d["error"] else ""))
        click.echo(f"Webhook URL:  {d['webhook_url']}")
        click.echo(f"Verify token: {d['verify_token']}")
        _table([[p["id"], p["name"]] for p in d["people"]], ["id", "name"])
        if d["pairing"]:
            click.echo("A pairing code is waiting to be used.")
    _show(ctx, data, human)

@messenger.command("connect")
@click.argument("team")
@click.option("--token", required=True, help="Page access token.")
@click.option("--app-secret", required=True, help="App secret (signs every delivery).")
@click.pass_context
def messenger_connect(ctx: click.Context, team: str, token: str, app_secret: str) -> None:
    """Connect a Facebook Page to a team (replaces any Page already connected)."""
    api = _api(ctx)
    d = api.call("PUT", f"/api/teams/{_team_id(api, team)}/messenger",
                 {"token": token, "app_secret": app_secret})
    click.echo(f"Connected {d['page']}.")
    click.echo(f"In the Meta console set the webhook to  {d['webhook_url']}")
    click.echo(f"with verify token  {d['verify_token']}  and subscribe to 'messages'. Then: messenger pair {team}")

@messenger.command("pair")
@click.argument("team")
@click.pass_context
def messenger_pair(ctx: click.Context, team: str) -> None:
    """Make a one-time code; message 'link CODE' to the Page to link a person."""
    api = _api(ctx)
    d = api.call("POST", f"/api/teams/{_team_id(api, team)}/messenger/pair")
    click.echo(f"From Messenger, message {d['page']}:  link {d['code']}")
    click.echo(f"The code works once, for {d['expires_in'] // 60} minutes.")

@messenger.command("unlink")
@click.argument("team")
@click.argument("person")
@click.pass_context
def messenger_unlink(ctx: click.Context, team: str, person: str) -> None:
    """Remove one linked person (by the id that 'status' shows)."""
    api = _api(ctx)
    api.call("DELETE", f"/api/teams/{_team_id(api, team)}/messenger/people/{person}")
    click.echo("Unlinked.")

@messenger.command("off")
@click.argument("team")
@click.pass_context
def messenger_off(ctx: click.Context, team: str) -> None:
    """Stop answering, keeping the connection and its linked people."""
    api = _api(ctx)
    api.call("POST", f"/api/teams/{_team_id(api, team)}/messenger/disable")
    click.echo("Messenger is off for this team.")

@messenger.command("disconnect")
@click.argument("team")
@click.pass_context
def messenger_disconnect(ctx: click.Context, team: str) -> None:
    """Forget the credentials and everyone linked."""
    api = _api(ctx)
    api.call("DELETE", f"/api/teams/{_team_id(api, team)}/messenger")
    click.echo("Disconnected.")

@cli.group("builder-bot")
def builder_bot() -> None:
    """Build and run teams by chatting with a Telegram bot (one per account)."""

@builder_bot.command("status")
@click.pass_context
def builder_bot_status(ctx: click.Context) -> None:
    """Whether a bot is connected, and which chats are linked."""
    api = _api(ctx)
    data = api.call("GET", "/api/builder-bot")

    def human(d):
        if not d["configured"]:
            click.echo("No bot connected. Use: builder-bot connect --token ...")
            return
        click.echo(f"Bot @{d['bot']} - {'on' if d['enabled'] else 'off'}"
                   + (f" - last error: {d['error']}" if d["error"] else ""))
        _table([[c["id"], c["name"]] for c in d["chats"]], ["chat", "name"])
        if d["pairing"]:
            click.echo("A pairing code is waiting to be used.")
    _show(ctx, data, human)

@builder_bot.command("connect")
@click.option("--token", required=True, help="Bot token from @BotFather.")
@click.pass_context
def builder_bot_connect(ctx: click.Context, token: str) -> None:
    """Connect a bot (it must not be a team's bot)."""
    d = _api(ctx).call("PUT", "/api/builder-bot", {"token": token})
    click.echo(f"Connected @{d['bot']}. Next: builder-bot pair")

@builder_bot.command("pair")
@click.pass_context
def builder_bot_pair(ctx: click.Context) -> None:
    """Make a one-time code; send '/start CODE' to the bot to link a chat."""
    d = _api(ctx).call("POST", "/api/builder-bot/pair")
    click.echo(f"Open @{d['bot']} in Telegram and send:  /start {d['code']}")
    click.echo(f"The code works once, for {d['expires_in'] // 60} minutes.")

@builder_bot.command("unlink")
@click.argument("chat", type=int)
@click.pass_context
def builder_bot_unlink(ctx: click.Context, chat: int) -> None:
    """Remove one linked chat."""
    _api(ctx).call("DELETE", f"/api/builder-bot/chats/{chat}")
    click.echo("Unlinked.")

@builder_bot.command("off")
@click.pass_context
def builder_bot_off(ctx: click.Context) -> None:
    """Stop listening, keeping the bot and its linked chats."""
    _api(ctx).call("POST", "/api/builder-bot/disable")
    click.echo("The builder bot is off.")

@builder_bot.command("disconnect")
@click.pass_context
def builder_bot_disconnect(ctx: click.Context) -> None:
    """Forget the bot token and every linked chat."""
    _api(ctx).call("DELETE", "/api/builder-bot")
    click.echo("Disconnected.")

@cli.group()
def dify() -> None:
    """Use Dify with AgentForge, both ways."""

@dify.command("schema")
@click.argument("team")
@click.pass_context
def dify_schema(ctx: click.Context, team: str) -> None:
    """Print the OpenAPI document to import into Dify as a custom tool.

    In Dify: Tools > Custom > Create custom tool > paste this. Set the
    authorization to API key / Bearer, with the team's webhook token
    (make one with the team's Triggers tab)."""
    api = _api(ctx)
    data = api.call("GET", f"/api/teams/{_team_id(api, team)}/webhook/dify-tool")
    click.echo(json.dumps(data, indent=2, ensure_ascii=False))

@dify.command("check")
@click.option("--url", required=True, help="Dify API address, e.g. http://localhost/v1")
@click.option("--key", required=True, help="The Dify app's API key (app-...).")
@click.pass_context
def dify_check(ctx: click.Context, url: str, key: str) -> None:
    """Try a Dify address and app key without saving anything."""
    api = _api(ctx)
    d = api.call("POST", "/api/mcp/dify/check",
                 {"url": url, "kind": "dify", "header_value": key})
    if not d.get("ok"):
        click.echo("Not working: " + (d.get("problem") or "unknown problem"))
        ctx.exit(1)
    click.echo(f"OK: {d.get('name') or 'Dify app'} ({d['mode']}"
               f"{', streams' if d.get('streams') else ''})")
    if d.get("description"):
        click.echo(d["description"])
    if d.get("inputs"):
        click.echo("Inputs an agent can send:")
        for i in d["inputs"]:
            extra = " (required)" if i.get("required") else ""
            opts = f" one of {', '.join(i['options'])}" if i.get("options") else ""
            click.echo(f"  {i['name']}: {i['type']}{extra}{opts}")
    if d.get("skipped_inputs"):
        click.echo("Not available to agents (files): " + ", ".join(d["skipped_inputs"]))

@dify.command("app")
@click.argument("name")
@click.option("--url", required=True, help="Dify API address, e.g. http://localhost/v1")
@click.option("--key", required=True, help="The Dify app's API key (app-...).")
@click.pass_context
def dify_app(ctx: click.Context, name: str, url: str, key: str) -> None:
    """Connect a Dify app as a connector; its `ask` tool is then switched on
    and given to agents like any connector tool."""
    api = _api(ctx)
    d = api.call("POST", "/api/mcp/servers",
                 {"name": name, "url": url, "kind": "dify", "header_value": key})
    if d.get("last_error"):
        click.echo(f"Saved, but: {d['last_error']}")
    else:
        click.echo(f"Connected {d['name']}. Tool: {d['tools'][0]['full_name']} "
                   "(switch it on, then give it to an agent).")

@dify.command("kb")
@click.argument("name")
@click.option("--url", required=True, help="Dify API address, e.g. http://localhost/v1")
@click.option("--dataset", required=True, help="The knowledge base id (a UUID).")
@click.option("--key", required=True, help="A Dify knowledge-base API key (not an app key).")
@click.pass_context
def dify_kb(ctx: click.Context, name: str, url: str, dataset: str, key: str) -> None:
    """Connect a Dify knowledge base; agents get a `search` tool that returns
    the best matching passages with their document names."""
    api = _api(ctx)
    d = api.call("POST", "/api/mcp/servers",
                 {"name": name, "url": url, "kind": "dify_kb",
                  "dataset_id": dataset, "header_value": key})
    if d.get("last_error"):
        click.echo(f"Saved, but: {d['last_error']}")
    else:
        click.echo(f"Connected {d['name']}. Tool: {d['tools'][0]['full_name']} "
                   "(give it to an agent in Team settings > Connectors).")

@cli.group()
def livekit() -> None:
    """Talk to a team by voice through LiveKit."""

@livekit.command("token")
@click.argument("team")
@click.pass_context
def livekit_token(ctx: click.Context, team: str) -> None:
    """A join token for a fresh room (valid 15 minutes). Join it from the
    LiveKit playground or any LiveKit client while the worker is running."""
    api = _api(ctx)
    d = api.call("POST", f"/api/teams/{_team_id(api, team)}/livekit/token")

    def human(x):
        click.echo(f"Server: {x['url']}\nRoom:   {x['room']}\nToken:  {x['token']}")
    _show(ctx, d, human)

@cli.group()
def voice() -> None:
    """Teach the builder your voice, so it answers only you."""

def _voice_line(d: dict) -> str:
    if not d.get("available"):
        return "Voice ID is not installed on the server. " + (d.get("install") or "")
    if not d.get("enrolled"):
        return (f"Not enrolled: {d.get('samples', 0)} of {d.get('needed', 3)} samples. "
                "Run: voice enroll CLIP...")
    return (f"Enrolled with {d['samples']} samples. Strictness: {d['strictness']} "
            f"(needs a match score of {d.get('threshold')}).")

@voice.command("status")
@click.pass_context
def voice_status(ctx: click.Context) -> None:
    """Whether your voice is enrolled, and how strict it is."""
    _show(ctx, _api(ctx).call("GET", "/api/voice/id"),
          lambda d: click.echo(_voice_line(d)))

@voice.command("enroll")
@click.argument("clips", nargs=-1, required=True, type=click.Path(exists=True, dir_okay=False))
@click.pass_context
def voice_enroll(ctx: click.Context, clips) -> None:
    """Add recordings of you speaking (2 to 9 seconds each, wav, mp3, m4a or
    webm). Six are needed, ten work best."""
    api = _api(ctx)
    results, last = [], {}
    for c in clips:
        f = Path(c)
        if f.stat().st_size > 5_000_000:
            raise click.ClickException(f"{f.name} is over 5 MB; use a shorter clip.")
        last = api.upload("/api/voice/id/enroll", "clip", f.name, f.read_bytes())
        results.append({"file": f.name, "ok": bool(last.get("ok")), "reason": last.get("reason", "")})
    def human(d):
        for r in d["results"]:
            click.echo(f"{r['file']}: " + ("saved" if r["ok"] else "refused - " + r["reason"]))
        click.echo(_voice_line(d["status"]))
    _show(ctx, {"results": results, "status": last}, human)

@voice.command("test")
@click.argument("clip", type=click.Path(exists=True, dir_okay=False))
@click.pass_context
def voice_test(ctx: click.Context, clip: str) -> None:
    """Check one recording against your voice."""
    f = Path(clip)
    d = _api(ctx).upload("/api/voice/id/verify", "clip", f.name, f.read_bytes())
    _show(ctx, d, lambda x: click.echo(
        f"{x['band']}: score {x.get('score')} (needs {x.get('threshold')})"
        + (f" - {x['reason']}" if x.get("reason") else "")))

@voice.command("strictness")
@click.argument("level", type=click.Choice(["strict", "normal", "relaxed"]))
@click.pass_context
def voice_strictness(ctx: click.Context, level: str) -> None:
    """How close a voice must be to yours."""
    d = _api(ctx).call("PUT", "/api/voice/id/strictness", {"level": level})
    _show(ctx, d, lambda x: click.echo(_voice_line(x)))

@voice.command("recent")
@click.pass_context
def voice_recent(ctx: click.Context) -> None:
    """The last ten checks made while listening."""
    d = _api(ctx).call("GET", "/api/voice/id/recent")
    _show(ctx, d, lambda x: _table(
        [[_stamp(c["at"]), c["band"], str(c["score"]), str(c["threshold"])]
         for c in x.get("checks", [])], ["when", "heard", "score", "needs"]))

@voice.command("delete")
@click.option("--yes", is_flag=True, help="Do not ask first.")
@click.pass_context
def voice_delete(ctx: click.Context, yes: bool) -> None:
    """Delete your stored voiceprint."""
    if not yes:
        click.confirm("Delete your voiceprint?", abort=True)
    d = _api(ctx).call("DELETE", "/api/voice/id")
    _show(ctx, d, lambda x: click.echo("Deleted. " + _voice_line(x)))

@cli.command()
@click.option("--team", default="", help="Only this team.")
@click.option("--action", default="", help="Only actions starting with this, e.g. agent.")
@click.option("--limit", default=40, show_default=True)
@click.option("--all", "everything", is_flag=True, help="Admins: every account.")
@click.pass_context
def audit(ctx: click.Context, team: str, action: str, limit: int,
          everything: bool) -> None:
    """Show who changed what, and when."""
    api = _api(ctx)
    q = f"limit={limit}&action={action}" + ("&everything=true" if everything else "")
    if team:
        q += f"&team_id={_team_id(api, team)}"
    data = api.call("GET", f"/api/audit?{q}")

    def human(d):
        _table([[_stamp(e["ts"]), e.get("username") or "-", e["action"],
                 e.get("team_name") or "", e.get("target") or "",
                 str(e.get("status") or "")]
                for e in d.get("events", [])],
               ["when", "who", "action", "team", "target", "result"])
    _show(ctx, data, human)

@cli.group()
def approvals() -> None:
    """Decide on actions that are waiting for a person."""

@approvals.command("list")
@click.pass_context
def approvals_list(ctx: click.Context) -> None:
    data = _api(ctx).call("GET", "/api/approvals/pending")

    def human(d):
        _table([[a["id"], a.get("agent", ""), (a.get("instruction") or "")[:60]]
                for a in d.get("approvals", [])], ["id", "agent", "wants to"])
    _show(ctx, data, human)

def _decide(ctx, aid: str, approve: bool, note: str) -> None:
    out = _api(ctx).call("POST", f"/api/approvals/{aid}/decide",
                         {"approve": approve, "note": note})
    click.echo(out.get("status", "done"))

@approvals.command("approve")
@click.argument("approval_id")
@click.option("--note", default="")
@click.pass_context
def approvals_approve(ctx, approval_id, note):
    """Let the waiting action go ahead."""
    _decide(ctx, approval_id, True, note)

@approvals.command("reject")
@click.argument("approval_id")
@click.option("--note", default="")
@click.pass_context
def approvals_reject(ctx, approval_id, note):
    """Stop the waiting action."""
    _decide(ctx, approval_id, False, note)

@cli.group()
def camera() -> None:
    """Camera awareness: the model files it needs (the camera itself runs in the browser)."""

def _camera_line(d: dict) -> str:
    models = d.get("models", {})
    lines = []
    for name, m in models.items():
        state = "ready" if m.get("ready") else "downloading" if m.get("busy") else "missing"
        lines.append(f"{name}: {state}" + (f" - {m['error']}" if m.get("error") else ""))
    head = "Camera models are ready." if d.get("ready") else "Camera models are not ready."
    tail = ("Turn the camera on in the account menu of the web page; "
            "only short text hints ever reach the server." if d.get("ready")
            else "Run: camera prepare")
    return "\n".join([head] + lines + [tail])

@camera.command("status")
@click.pass_context
def camera_status(ctx: click.Context) -> None:
    """Whether the camera model files are on this machine."""
    _show(ctx, _api(ctx).call("GET", "/api/vision/models"),
          lambda d: click.echo(_camera_line(d)))

@camera.command("prepare")
@click.option("--wait/--no-wait", default=True, help="Wait until the download is finished.")
@click.option("--timeout", default=600, show_default=True, help="Seconds to wait.")
@click.pass_context
def camera_prepare(ctx: click.Context, wait: bool, timeout: int) -> None:
    """Download the camera model files once (needs internet the first time)."""
    api = _api(ctx)
    api.call("POST", "/api/vision/models/prepare")
    d = api.call("GET", "/api/vision/models")
    end = time.time() + timeout
    while wait and not d.get("ready") and time.time() < end:
        bad = [m for m in d.get("models", {}).values() if m.get("error") and not m.get("busy")]
        if bad:
            break
        time.sleep(1.5)
        d = api.call("GET", "/api/vision/models")
    _show(ctx, d, lambda x: click.echo(_camera_line(x)))

def main() -> None:
    cli(prog_name="agentforge")

if __name__ == "__main__":
    main()
