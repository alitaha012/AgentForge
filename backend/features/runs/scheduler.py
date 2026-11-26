from __future__ import annotations

import asyncio
import threading
import time
from datetime import datetime
from typing import Any, Dict, List, Optional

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


def fire_team(row: Dict[str, Any], message: str, note: str,
              source: str = "auto", replay_of: str = "",
              spec_version: Optional[int] = None) -> Optional[str]:
    """Fire one team right now, outside any request/response cycle -- the
    shared engine behind both the scheduler and the webhook trigger. Reuses
    the exact same pipeline a manual run from the dashboard goes through
    (service.stream_run) -- same DB writes, same usage/notes cleanup, same
    error handling.

    `row` needs only `id`, `user_id`, `name` and a parsed `spec` dict, so
    either teams_repo.list_teams_with_schedule()'s rows or a plain
    teams_repo.get_team() result works as `row`.

    The run itself (the actual agent turns, which can take anywhere from
    seconds to minutes) executes in a background thread; this function
    returns the new run's id as soon as the run is safely under way, never
    blocking the caller on how long the run takes. That matters for both
    callers: a webhook trigger needs to hand back a fast HTTP response, and
    the scheduler's own poll tick must not let one slow team delay every
    other team due in the same tick (they used to run strictly one after
    another, each blocking the tick until it finished).

    Returns None if the run could not even be started -- no such owner, or
    the spec fails to validate -- in which case nothing was created and
    there is nothing for a caller to report or poll. Once a run_id exists
    it is always returned immediately, even though the run it names may
    still fail later in the background: that failure lives in the run's
    own trace and status (stream_run's own finally block guarantees that),
    and nothing about it should ever propagate back to whoever fired this."""
    # Imported lazily: service.py pulls in the whole container (and
    # therefore the orchestrator, hermes runtime, etc.) at import time,
    # which is heavier than this module should cost everyone who merely
    # imports it (e.g. a test that only wants due_teams()).
    from . import service

    if row.get("active") == 0:
        return None
    try:
        spec = TeamSpec.model_validate(row["spec"])
        owner = auth_repo.get_user(row["user_id"])
        if not owner:
            return None
        user = {"id": row["user_id"], "username": owner["username"]}
        run_id = repository.start_run(row["id"], message, row["user_id"],
                                       source=source)
        repository.tag_run(run_id, replay_of, spec_version)
    except Exception:
        return None

    def _drive() -> None:
        try:
            response = service.stream_run(spec, message, user, run_id, row["name"],
                                          note=note)
            asyncio.run(_drain(response))
        except Exception:
            pass

    threading.Thread(target=_drive, daemon=True,
                     name=f"agentforge-fire-{run_id}").start()
    return run_id


def run_team_now(row: Dict[str, Any]) -> None:
    """Fire one team because its own schedule says to, then record when the
    schedule last fired it. The bookkeeping timestamp is set as soon as the
    run is kicked off -- fire_team() starts the actual work in the
    background and returns right away -- so a long-running team never
    delays the next poll tick, or any sibling team due in this same tick,
    from firing on schedule."""
    sched = (row.get("spec") or {}).get("schedule") or {}
    message = sched.get("message") or (
        (row.get("spec") or {}).get("main_agent") or {}).get("goal", "")
    fire_team(row, message, note="started by its schedule")
    teams_repo.set_last_scheduled_run(row["id"], time.time())


def _tick() -> None:
    rows = teams_repo.list_teams_with_schedule()
    for row in due_teams(rows, datetime.now()):
        run_team_now(row)
    # Test suites have their own timetable; imported here because the
    # evals package itself uses this module to start the runs it tests.
    try:
        from ..evals import schedule as test_schedule
        test_schedule.start_due()
    except Exception:
        pass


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
