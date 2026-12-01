from __future__ import annotations

import time

import click

from .core import cli, get_api, show_result

@cli.group()
def camera() -> None:
    """Camera awareness: the model files it needs (the camera itself runs in the browser)."""

def _camera_line(d: dict) -> str:
    models = d.get("models", {})
    lines = []
    for name, m in models.items():
        state = "ready" if m.get("ready") else "downloading" if m.get("busy") else "missing"
        lines.append(f"{name}: {state}" + (f" - {m['error']}" if m.get("error") else ""))
    head = "Camera models are ready." if d.get("ready") else "Camera models are not ready."
    tail = ("Turn the camera on in the account menu of the web page; "
            "only short text hints ever reach the server." if d.get("ready")
            else "Run: camera prepare")
    return "\n".join([head] + lines + [tail])

@camera.command("status")
@click.pass_context
def camera_status(ctx: click.Context) -> None:
    """Whether the camera model files are on this machine."""
    show_result(ctx, get_api(ctx).call("GET", "/api/vision/models"),
          lambda d: click.echo(_camera_line(d)))

@camera.command("prepare")
@click.option("--wait/--no-wait", default=True, help="Wait until the download is finished.")
@click.option("--timeout", default=600, show_default=True, help="Seconds to wait.")
@click.pass_context
def camera_prepare(ctx: click.Context, wait: bool, timeout: int) -> None:
    """Download the camera model files once (needs internet the first time)."""
    api = get_api(ctx)
    api.call("POST", "/api/vision/models/prepare")
    d = api.call("GET", "/api/vision/models")
    end = time.time() + timeout
    while wait and not d.get("ready") and time.time() < end:
        bad = [m for m in d.get("models", {}).values() if m.get("error") and not m.get("busy")]
        if bad:
            break
        time.sleep(1.5)
        d = api.call("GET", "/api/vision/models")
    show_result(ctx, d, lambda x: click.echo(_camera_line(x)))
