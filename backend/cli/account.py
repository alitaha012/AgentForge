from __future__ import annotations

import click

from .core import cli, get_api, show_result, save_state, clear_state

@cli.command()
@click.option("--user", prompt=True)
@click.option("--password", prompt=True, hide_input=True)
@click.pass_context
def login(ctx: click.Context, user: str, password: str) -> None:
    """Sign in and remember the session."""
    api = get_api(ctx, need_login=False)
    token = api.login(user, password)
    save_state(api.server, token)
    click.echo(f"Signed in as {user.strip()} on {api.server}")

@cli.command()
@click.pass_context
def logout(ctx: click.Context) -> None:
    """Sign out and forget the saved session."""
    try:
        get_api(ctx).call("POST", "/api/auth/logout")
    except click.ClickException:
        pass
    clear_state()
    click.echo("Signed out.")

@cli.command()
@click.pass_context
def whoami(ctx: click.Context) -> None:
    """Show who you are signed in as."""
    me = get_api(ctx).call("GET", "/api/auth/me")
    show_result(ctx, me, lambda d: click.echo(
        f"{d['username']} on {ctx.obj['server']}" if d.get("signed_in")
        else "Not signed in."))

@cli.command()
@click.pass_context
def status(ctx: click.Context) -> None:
    """Show the server's runtime and model status."""
    data = get_api(ctx).call("GET", "/api/status")
    show_result(ctx, data, lambda d: [click.echo(f"{k}: {v}") for k, v in d.items()
                                if not isinstance(v, (dict, list))])
