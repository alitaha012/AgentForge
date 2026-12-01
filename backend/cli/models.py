from __future__ import annotations

from urllib.parse import quote

import click

from .core import cli, get_api, show_result, print_table, resolve_team

@cli.group()
def models() -> None:
    """Which model each agent runs on, and what it costs."""

def _price(v):
    return "?" if v is None else f"${v:g}"

@models.command("list")
@click.pass_context
def models_list(ctx: click.Context) -> None:
    """The model catalogue: quality, price per million tokens, and what is switched on."""
    api = get_api(ctx)
    data = api.call("GET", "/api/models")

    def human(d):
        print_table([[("on" if m["enabled"] else "off"), m["provider"] or "-", m["model"],
                 m["quality"], f"{_price(m['price_in'])} / {_price(m['price_out'])}"
                 + (" ~" if m.get("estimated") else "")]
                for m in d["models"]],
               ["state", "provider", "model", "quality", "$ in / out per M tokens"])
        click.echo("\n~ = price not confirmed; an admin can correct it with: models set")
    show_result(ctx, data, human)

@models.command("plan")
@click.argument("team")
@click.pass_context
def models_plan(ctx: click.Context, team: str) -> None:
    """Which model each agent would run on, why, and a rough cost per run."""
    api = get_api(ctx)
    data = api.call("GET", f"/api/teams/{resolve_team(api, team)}/models")

    def human(d):
        click.echo(f"Policy: {d['policy']}")
        print_table([[a["agent"], a["needs"],
                 (f"{a['provider']}/{a['model']}".strip("/") or "server default"),
                 "-" if a["est_run_cost"] is None else f"${a['est_run_cost']:.4f}",
                 a["why"]] for a in d["agents"]],
               ["agent", "needs", "model", "~per run", "why"])
        click.echo(f"\nAbout ${d['est_run_cost']:.4f} per run. {d['note']}")
    show_result(ctx, data, human)

@models.command("policy")
@click.argument("team")
@click.argument("policy", type=click.Choice(["manual", "cheapest", "balanced", "best"]))
@click.pass_context
def models_policy(ctx: click.Context, team: str, policy: str) -> None:
    """How a team's models are chosen: manual, cheapest, balanced or best."""
    api = get_api(ctx)
    api.call("PUT", f"/api/teams/{resolve_team(api, team)}/models", {"policy": policy})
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
    api = get_api(ctx)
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
    api = get_api(ctx)
    api.call("DELETE", f"/api/models?provider={quote(provider)}&model={quote(model)}")
    click.echo("Back to the built-in entry." )
