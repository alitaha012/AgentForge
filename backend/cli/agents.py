from __future__ import annotations

from typing import Any, Dict, List

import click

from .core import cli, get_api, show_result, print_table, resolve_team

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
    api = get_api(ctx)
    detail = api.call("GET", f"/api/teams/{resolve_team(api, team)}")
    show_result(ctx, detail.get("spec", {}), lambda s: print_table(
        _agent_rows(s), ["agent", "role", "state", "model", "leads"]))

def _patch_agent(ctx, team, agent, body, done):
    api = get_api(ctx)
    api.call("PATCH", f"/api/teams/{resolve_team(api, team)}/agents/{agent}", body)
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
    api = get_api(ctx)
    out = api.call("POST",
                   f"/api/teams/{resolve_team(api, team)}/agents/{agent}/clone",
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
    api = get_api(ctx)
    tid = resolve_team(api, team)
    if not yes:
        click.confirm(f"Delete agent '{agent}'?", abort=True)
    api.call("DELETE", f"/api/teams/{tid}/agents/{agent}")
    click.echo(f"Deleted {agent}.")
