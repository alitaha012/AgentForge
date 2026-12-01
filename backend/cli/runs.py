from __future__ import annotations

import json
import sys
import time
from typing import Any, Dict

import click

from .core import cli, Api, get_api, show_result, print_table, format_time, resolve_team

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
    api = get_api(ctx)
    tid = resolve_team(api, team)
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
    data = get_api(ctx).call("GET", "/api/runs")

    def human(d):
        print_table([[r["id"][:8], (r.get("team_name") or "")[:20],
                 r.get("status", ""), format_time(r.get("created")),
                 str(r.get("agent_calls", 0)),
                 f"${r.get('estimated_cost_usd') or 0:.3f}",
                 (r.get("message") or "")[:40]]
                for r in d.get("runs", [])],
               ["id", "team", "status", "started", "calls", "cost", "request"])
    show_result(ctx, data, human)

def resolve_run(api: Api, ref: str) -> str:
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
    api = get_api(ctx)
    data = api.call("GET", f"/api/runs/{resolve_run(api, run_id)}/trace")

    def human(d):
        for row in d.get("trace", []):
            _print_event({"kind": row["kind"], "agent": row["agent"],
                          "text": row["detail"]})
    show_result(ctx, data, human)

@runs.command("watch")
@click.argument("run_id")
@click.option("--every", default=2.0, show_default=True, help="Seconds between checks.")
@click.pass_context
def runs_watch(ctx: click.Context, run_id: str, every: float) -> None:
    """Follow a run live until it finishes."""
    api = get_api(ctx)
    rid = resolve_run(api, run_id)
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
    api = get_api(ctx)
    out = api.call("POST", f"/api/runs/{resolve_run(api, run_id)}/cancel")
    click.echo("Cancelled." if out.get("ok") else out.get("detail", "Not running."))

@runs.command("rate")
@click.argument("run_id")
@click.argument("verdict", type=click.Choice(["good", "bad"]))
@click.option("--comment", "-c", default="", help="What was right or wrong; the team reads it next run.")
@click.pass_context
def runs_rate(ctx: click.Context, run_id: str, verdict: str, comment: str) -> None:
    """Tell the team whether a run was good."""
    api = get_api(ctx)
    api.call("POST", f"/api/runs/{resolve_run(api, run_id)}/feedback",
             {"rating": 1 if verdict == "good" else -1, "comment": comment})
    click.echo("Thanks. The team will see this on its next run.")
