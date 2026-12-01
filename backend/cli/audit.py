from __future__ import annotations

import click

from .core import cli, get_api, show_result, print_table, format_time, resolve_team

@cli.command()
@click.option("--team", default="", help="Only this team.")
@click.option("--action", default="", help="Only actions starting with this, e.g. agent.")
@click.option("--limit", default=40, show_default=True)
@click.option("--all", "everything", is_flag=True, help="Admins: every account.")
@click.pass_context
def audit(ctx: click.Context, team: str, action: str, limit: int,
          everything: bool) -> None:
    """Show who changed what, and when."""
    api = get_api(ctx)
    q = f"limit={limit}&action={action}" + ("&everything=true" if everything else "")
    if team:
        q += f"&team_id={resolve_team(api, team)}"
    data = api.call("GET", f"/api/audit?{q}")

    def human(d):
        print_table([[format_time(e["ts"]), e.get("username") or "-", e["action"],
                 e.get("team_name") or "", e.get("target") or "",
                 str(e.get("status") or "")]
                for e in d.get("events", [])],
               ["when", "who", "action", "team", "target", "result"])
    show_result(ctx, data, human)
