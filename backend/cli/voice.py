from __future__ import annotations

from pathlib import Path

import click

from .core import cli, get_api, show_result, print_table, format_time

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
    show_result(ctx, get_api(ctx).call("GET", "/api/voice/id"),
          lambda d: click.echo(_voice_line(d)))

@voice.command("enroll")
@click.argument("clips", nargs=-1, required=True, type=click.Path(exists=True, dir_okay=False))
@click.pass_context
def voice_enroll(ctx: click.Context, clips) -> None:
    """Add recordings of you speaking (2 to 9 seconds each, wav, mp3, m4a or
    webm). Six are needed, ten work best."""
    api = get_api(ctx)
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
    show_result(ctx, {"results": results, "status": last}, human)

@voice.command("test")
@click.argument("clip", type=click.Path(exists=True, dir_okay=False))
@click.pass_context
def voice_test(ctx: click.Context, clip: str) -> None:
    """Check one recording against your voice."""
    f = Path(clip)
    d = get_api(ctx).upload("/api/voice/id/verify", "clip", f.name, f.read_bytes())
    show_result(ctx, d, lambda x: click.echo(
        f"{x['band']}: score {x.get('score')} (needs {x.get('threshold')})"
        + (f" - {x['reason']}" if x.get("reason") else "")))

@voice.command("strictness")
@click.argument("level", type=click.Choice(["strict", "normal", "relaxed"]))
@click.pass_context
def voice_strictness(ctx: click.Context, level: str) -> None:
    """How close a voice must be to yours."""
    d = get_api(ctx).call("PUT", "/api/voice/id/strictness", {"level": level})
    show_result(ctx, d, lambda x: click.echo(_voice_line(x)))

@voice.command("recent")
@click.pass_context
def voice_recent(ctx: click.Context) -> None:
    """The last ten checks made while listening."""
    d = get_api(ctx).call("GET", "/api/voice/id/recent")
    show_result(ctx, d, lambda x: print_table(
        [[format_time(c["at"]), c["band"], str(c["score"]), str(c["threshold"])]
         for c in x.get("checks", [])], ["when", "heard", "score", "needs"]))

@voice.command("delete")
@click.option("--yes", is_flag=True, help="Do not ask first.")
@click.pass_context
def voice_delete(ctx: click.Context, yes: bool) -> None:
    """Delete your stored voiceprint."""
    if not yes:
        click.confirm("Delete your voiceprint?", abort=True)
    d = get_api(ctx).call("DELETE", "/api/voice/id")
    show_result(ctx, d, lambda x: click.echo("Deleted. " + _voice_line(x)))
