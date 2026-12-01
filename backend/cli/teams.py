from __future__ import annotations


import click

from .core import cli, get_api, show_result, print_table, format_time, resolve_team

@cli.group()
def teams() -> None:
    """List, switch, clone and delete teams (companies)."""

@teams.command("list")
@click.pass_context
def teams_list(ctx: click.Context) -> None:
    api = get_api(ctx)
    data = api.call("GET", "/api/teams")

    def human(d):
        print_table([[t["id"][:8], t["name"],
                 "on" if t.get("active", 1) else "OFF",
                 t.get("role", "owner"), t.get("owner") or "you",
                 format_time(t.get("created"))]
                for t in d.get("teams", [])],
               ["id", "name", "state", "your role", "owner", "created"])
    show_result(ctx, data, human)

@teams.command("on")
@click.argument("team")
@click.pass_context
def teams_on(ctx: click.Context, team: str) -> None:
    """Switch a team on."""
    api = get_api(ctx)
    api.call("PATCH", f"/api/teams/{resolve_team(api, team)}/active", {"active": True})
    click.echo(f"{team} is on.")

@teams.command("off")
@click.argument("team")
@click.pass_context
def teams_off(ctx: click.Context, team: str) -> None:
    """Switch a team off: no manual runs, schedule or webhook until it is on."""
    api = get_api(ctx)
    api.call("PATCH", f"/api/teams/{resolve_team(api, team)}/active", {"active": False})
    click.echo(f"{team} is off.")

@teams.command("clone")
@click.argument("team")
@click.argument("new_name")
@click.pass_context
def teams_clone(ctx: click.Context, team: str, new_name: str) -> None:
    """Copy a team's setup under a new name (no files, memory or history)."""
    api = get_api(ctx)
    out = api.call("POST", f"/api/teams/{resolve_team(api, team)}/clone",
                   {"name": new_name})
    if not out.get("created"):
        msgs = "; ".join(i.get("message", "") for i in out.get("issues", [])
                         if i.get("level") == "error")
        raise click.ClickException(f"Could not clone: {msgs or out}")
    show_result(ctx, out, lambda d: click.echo(
        f"Created {new_name} ({d['team_id'][:8]})"))

@teams.command("members")
@click.argument("team")
@click.pass_context
def teams_members(ctx: click.Context, team: str) -> None:
    """Show your role on a team and, if you own it, who it is shared with."""
    api = get_api(ctx)
    out = api.call("GET", f"/api/teams/{resolve_team(api, team)}/members")

    def human(d):
        click.echo(f"Your role: {d.get('role')}"
                   + (f" (owner: {d['owner']})" if d.get("owner") else ""))
        if "members" in d:
            print_table([[m["username"], m["role"], format_time(m.get("created"))]
                    for m in d["members"]], ["account", "role", "since"])
    show_result(ctx, out, human)

@teams.command("share")
@click.argument("team")
@click.argument("username")
@click.option("--role", type=click.Choice(["viewer", "operator"]),
              default="viewer", show_default=True,
              help="viewer reads; operator can also run, cancel and approve.")
@click.pass_context
def teams_share(ctx: click.Context, team: str, username: str, role: str) -> None:
    """Give another account access to a team you own."""
    api = get_api(ctx)
    api.call("PUT", f"/api/teams/{resolve_team(api, team)}/members/{username}",
             {"role": role})
    click.echo(f"{username} can now {'run and approve on' if role == 'operator' else 'view'} {team}.")

@teams.command("unshare")
@click.argument("team")
@click.argument("username")
@click.pass_context
def teams_unshare(ctx: click.Context, team: str, username: str) -> None:
    """Remove someone's access (or leave a team shared with you)."""
    api = get_api(ctx)
    api.call("DELETE", f"/api/teams/{resolve_team(api, team)}/members/{username}")
    click.echo(f"{username} no longer has access to {team}.")

@teams.command("project")
@click.argument("team")
@click.argument("name", default="")
@click.pass_context
def teams_project(ctx: click.Context, team: str, name: str) -> None:
    """Put a team in a project so it shares that project's memory (no name clears it)."""
    api = get_api(ctx)
    out = api.call("PUT", f"/api/teams/{resolve_team(api, team)}/project",
                   {"project": name})
    click.echo(f"{team} is in project '{out['project']}'." if out["project"]
               else f"{team} is not in a project.")

@teams.command("workflow")
@click.argument("team")
@click.argument("mode", required=False, type=click.Choice(["auto", "sequential", "parallel"]))
@click.pass_context
def teams_workflow(ctx: click.Context, team: str, mode: str) -> None:
    """Show or set how the supervisor sends work out: auto, sequential or parallel."""
    api = get_api(ctx)
    tid = resolve_team(api, team)
    out = (api.call("PUT", f"/api/teams/{tid}/workflow", {"workflow": mode}) if mode
           else api.call("GET", f"/api/teams/{tid}/workflow"))
    click.echo(f"{team} workflow: {out['workflow']}")

@teams.command("learning")
@click.argument("team")
@click.argument("mode", required=False, type=click.Choice(["auto", "review"]))
@click.pass_context
def teams_learning(ctx: click.Context, team: str, mode: str) -> None:
    """Show or set whether feedback is used right away (auto) or waits for you (review)."""
    api = get_api(ctx)
    tid = resolve_team(api, team)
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
    api = get_api(ctx)
    status = "approved" if decision == "approve" else "rejected"
    out = api.call("PATCH", f"/api/teams/{resolve_team(api, team)}/lessons/{run_id}",
                   {"status": status})
    click.echo(f"{run_id}: {out['lesson']['status']} ({out['pending']} still waiting)")

@teams.command("delete")
@click.argument("team")
@click.option("--yes", is_flag=True, help="Do not ask first.")
@click.pass_context
def teams_delete(ctx: click.Context, team: str, yes: bool) -> None:
    """Delete a team with its runs, memory and files. This cannot be undone."""
    api = get_api(ctx)
    tid = resolve_team(api, team)
    if not yes:
        click.confirm(f"Delete '{team}' and everything in it?", abort=True)
    out = api.call("DELETE", f"/api/teams/{tid}")
    click.echo(f"Deleted {out.get('deleted', team)}.")

@cli.command()
@click.argument("team")
@click.pass_context
def org(ctx: click.Context, team: str) -> None:
    """Show the company as an org chart, grouped by department."""
    api = get_api(ctx)
    chart = api.call("GET", f"/api/teams/{resolve_team(api, team)}/org")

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
        print_table([[x["name"], ", ".join(x["agents"])] for x in d["departments"]],
               ["department", "agents"])
    show_result(ctx, chart, human)
