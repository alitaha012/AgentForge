from __future__ import annotations

import click

from .core import cli, get_api, show_result, print_table

@cli.group()
def approvals() -> None:
    """Decide on actions that are waiting for a person."""

@approvals.command("list")
@click.pass_context
def approvals_list(ctx: click.Context) -> None:
    data = get_api(ctx).call("GET", "/api/approvals/pending")

    def human(d):
        print_table([[a["id"], a.get("agent", ""), (a.get("instruction") or "")[:60]]
                for a in d.get("approvals", [])], ["id", "agent", "wants to"])
    show_result(ctx, data, human)

def _decide(ctx, aid: str, approve: bool, note: str) -> None:
    out = get_api(ctx).call("POST", f"/api/approvals/{aid}/decide",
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
