from __future__ import annotations

import asyncio
import threading
import time
from datetime import datetime
from typing import Any, Dict, List

from ..auth import repository as auth_repo
from ..teams import repository as teams_repo
from ..teams.schema import TeamSpec
from . import repository

# How often the background thread wakes up to check for due teams. Short
# enough that a schedule fires within a minute of its target time; long
# enough not to hammer the DB in a tight loop.
_POLL_SECONDS = 30

_started = False
_start_lock = threading.Lock()


def due_teams(rows: List[Dict[str, Any]], now: datetime) -> List[Dict[str, Any]]:
    """Pure and easily tested in isolation: given team rows (each with a
    parsed `spec` dict and a `last_scheduled_run` timestamp, as
    teams_repo.list_teams_with_schedule() returns them) and the current
    time, return the ones whose schedule says to fire right now.

    A team only fires once per matching minute -- last_scheduled_run is
    compared against the start of the current minute, so a poll tick that
    lands twice inside the same minute (the 30s cadence can do that right
    at a minute boundary) never double-fires a team."""
    minute_start = now.replace(second=0, microsecond=0).timestamp()
    due = []
    for row in rows:
        sched = (row.get("spec") or {}).get("schedule") or {}
        if not sched.get("enabled"):
            continue
        days = sched.get("days") or list(range(7))
        if now.weekday() not in days:
            continue
        if sched.get("hour", -1) != now.hour or sched.get("minute", -1) != now.minute:
            continue
        if (row.get("last_scheduled_run") or 0) >= minute_start:
            continue
        due.append(row)
    return due


async def _drain(response) -> None:
    async for _ in response.body_iterator:
        pass


def run_team_now(row: Dict[str, Any]) -> None:
    """Fire one team's scheduled run. Reuses the exact same pipeline a
    manual run from the dashboard goes through (service.stream_run) --
    same DB writes, same usage/notes cleanup, same error handling -- just
    driven to completion here instead of streamed to a waiting browser."""
    # Imported lazily: service.py pulls in the whole container (and
    # therefore the orchestrator, hermes runtime, etc.) at import time,
    # which is heavier than this module should cost everyone who merely
    # imports it (e.g. a test that only wants due_teams()).
    from . import service

    team_id = row["id"]
    try:
        spec = TeamSpec.model_validate(row["spec"])
        owner = auth_repo.get_user(row["user_id"])
        if not owner:
            return
        user = {"id": row["user_id"], "username": owner["username"]}
        message = spec.schedule.message or spec.main_agent.goal
        run_id = repository.start_run(team_id, message, row["user_id"])
        response = service.stream_run(spec, message, user, run_id, row["name"],
                                      note="started by its schedule")
        asyncio.run(_drain(response))
    except Exception:
        # A scheduled run failing (bad spec, runtime down, whatever) must
        # never take the whole scheduler thread down with it -- the next
        # tick, and every other team's schedule, has to keep working.
        pass
    finally:
        teams_repo.set_last_scheduled_run(team_id, time.time())


def _tick() -> None:
    rows = teams_repo.list_teams_with_schedule()
    for row in due_teams(rows, datetime.now()):
        run_team_now(row)


def _loop() -> None:
    while True:
        try:
            _tick()
        except Exception:
            pass
        time.sleep(_POLL_SECONDS)


def start() -> None:
    """Start the background poll thread. Idempotent -- safe to call more
    than once (an app-reload calling the startup hook again, say)."""
    global _started
    with _start_lock:
        if _started:
            return
        _started = True
        threading.Thread(target=_loop, daemon=True,
                         name="agentforge-scheduler").start()
