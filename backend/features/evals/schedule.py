"""Run a team's saved tests on a timetable, and say so when they fail.

A work schedule makes a team do its job while nobody is watching; this makes
sure it is still doing it well. The usual way a team breaks is quietly: a
model is updated, a provider changes, an upstream page moves. A suite that
runs every morning and posts to the team's delivery URL when something
fails turns that into a message instead of a surprise.
"""
from __future__ import annotations

import time
from datetime import datetime
from typing import Any, Dict, List

from ..teams import repository as teams_repo
from . import repository, runner

NOTIFY_CHOICES = ("failures", "always")


def normalize(data: Dict[str, Any]) -> Dict[str, Any]:
    """Clamp whatever was sent into a schedule that can't misfire."""
    def num(v, lo, hi, default):
        try:
            return max(lo, min(hi, int(v)))
        except (TypeError, ValueError):
            return default
    days = sorted({d for d in (data.get("days") or []) if isinstance(d, int)
                   and 0 <= d <= 6}) or list(range(7))
    notify = data.get("notify")
    return {"enabled": bool(data.get("enabled")),
            "hour": num(data.get("hour"), 0, 23, 7),
            "minute": num(data.get("minute"), 0, 59, 0),
            "days": days,
            "notify": notify if notify in NOTIFY_CHOICES else "failures"}


def due(rows: List[Dict[str, Any]], now: datetime) -> List[Dict[str, Any]]:
    """Pure: which teams' test schedules say to start right now. Like the
    work schedule, a team starts at most once per matching minute."""
    minute_start = now.replace(second=0, microsecond=0).timestamp()
    out = []
    for row in rows:
        s = row.get("tests_schedule") or {}
        if not s.get("enabled"):
            continue
        if now.weekday() not in (s.get("days") or list(range(7))):
            continue
        if s.get("hour", -1) != now.hour or s.get("minute", -1) != now.minute:
            continue
        if (row.get("tests_last_run") or 0) >= minute_start:
            continue
        out.append(row)
    return out


def start_due(now: datetime = None) -> int:
    """Start every suite that is due. A team with no tests, or one whose
    suite is still running, is skipped (and still marked, so it isn't
    retried every poll for the rest of the minute). Returns how many began."""
    started = 0
    for row in due(teams_repo.list_teams_with_tests_schedule(),
                   now or datetime.now()):
        teams_repo.set_tests_last_run(row["id"], time.time())
        cases = repository.list_cases(row["id"])
        if not cases:
            continue
        if runner.total_attempts(cases) > runner.max_attempts_per_suite():
            continue
        if runner.start_suite(row["id"], trigger="scheduled"):
            started += 1
    return started
