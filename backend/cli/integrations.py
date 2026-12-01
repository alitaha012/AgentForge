from __future__ import annotations

import json

import click

from .core import cli, get_api, show_result, resolve_team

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
    api = get_api(ctx)
    data = api.call("GET", f"/api/teams/{resolve_team(api, team)}/webhook/dify-tool")
    click.echo(json.dumps(data, indent=2, ensure_ascii=False))

@dify.command("check")
@click.option("--url", required=True, help="Dify API address, e.g. http://localhost/v1")
@click.option("--key", required=True, help="The Dify app's API key (app-...).")
@click.pass_context
def dify_check(ctx: click.Context, url: str, key: str) -> None:
    """Try a Dify address and app key without saving anything."""
    api = get_api(ctx)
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
    api = get_api(ctx)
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
    api = get_api(ctx)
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
    api = get_api(ctx)
    d = api.call("POST", f"/api/teams/{resolve_team(api, team)}/livekit/token")

    def human(x):
        click.echo(f"Server: {x['url']}\nRoom:   {x['room']}\nToken:  {x['token']}")
    show_result(ctx, d, human)
