from __future__ import annotations

from urllib.parse import quote

import click

from .core import cli, Api, get_api, show_result, print_table, resolve_team

def _mem_base(api: Api, scope: str, team: str, project: str) -> str:
    if scope == "user":
        return "/api/memory/user"
    if scope == "project":
        if not project:
            raise click.ClickException("Say which project: --project NAME")
        return f"/api/projects/{quote(project)}/memory"
    if not team:
        raise click.ClickException("Say which team: --team NAME")
    return f"/api/teams/{resolve_team(api, team)}/memory"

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
    api = get_api(ctx)
    data = api.call("GET", _mem_base(api, scope, team, project))

    def human(d):
        if not d.get("enabled", True):
            click.echo("(memory is switched off for this scope)")
        print_table([[n["id"][:8], n["source"], n["text"]] for n in d["notes"]],
               ["id", "by", "note"])
    show_result(ctx, data, human)

@memory.command("add")
@click.argument("text")
@_scoped
@click.pass_context
def memory_add(ctx, text, scope, team, project):
    api = get_api(ctx)
    out = api.call("POST", _mem_base(api, scope, team, project), {"text": text})
    click.echo(f"Remembered ({scope}): {out['note']['text']}")

@memory.command("remove")
@click.argument("note_id")
@_scoped
@click.pass_context
def memory_remove(ctx, note_id, scope, team, project):
    api = get_api(ctx)
    base = _mem_base(api, scope, team, project)
    notes = api.call("GET", base).get("notes", [])
    found = [n for n in notes if n["id"].startswith(note_id)]
    if len(found) != 1:
        raise click.ClickException(f"No single note matches '{note_id}'.")
    api.call("DELETE", f"{base}/{found[0]['id']}")
    click.echo("Removed.")
