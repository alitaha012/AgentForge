"""Run a team's saved tests and score them.

Each case is sent to the team exactly like a message typed into the chat (the
same run pipeline, cost tracking and trace), as often as the case says,
because the same prompt gives different valid answers every time. A case
passes when enough of its attempts pass every criterion; the whole suite is
then compared with the previous finished one, so what matters is named: which
cases got worse, which got better, and what it cost.
"""
from __future__ import annotations

import math
import threading
import time
from typing import Any, Callable, Dict, List, Optional, Tuple

from ...config import int_env
from ..runs import repository as runs_repo
from ..runs import scheduler
from ..teams import repository as teams_repo
from . import criteria as crit_mod
from . import repository

POLL_S = 1.0


def max_attempts_per_suite() -> int:
    return max(1, int_env("AGENTFORGE_TEST_MAX_ATTEMPTS", 40))


def needed(attempts: int) -> int:
    """How many attempts must pass for a case to pass: two thirds, rounded
    up. One attempt must pass; of three, two; of five, four."""
    return max(1, math.ceil(attempts * 2 / 3))


def total_attempts(cases: List[Dict[str, Any]]) -> int:
    return sum(max(1, int(c.get("attempts") or 1)) for c in cases)


def make_judge() -> Callable[[str, str, str], Tuple[bool, str]]:
    # Imported when needed: the container builds the whole runtime.
    from ...container import RUNTIME

    def judge(request: str, answer: str, claim: str) -> Tuple[bool, str]:
        try:
            reply = RUNTIME.chat(crit_mod.judge_prompt(request, answer, claim),
                                 temperature=0.0, role="worker", stage="judge")
        except Exception as e:
            return False, f"the grader failed: {str(e)[:150]}"
        return crit_mod.read_verdict(reply)

    return judge


def _produced(run_id: str) -> str:
    rows = runs_repo.get_trace(run_id)
    return " ".join(r["detail"] or "" for r in rows
                    if r["kind"] in ("produced", "files_produced"))


def _wait_finished(run_id: str, limit_s: float) -> Optional[Dict[str, Any]]:
    end = time.monotonic() + limit_s
    while time.monotonic() < end:
        run = runs_repo.get_run(run_id)
        if run and run.get("finished"):
            return run
        time.sleep(POLL_S)
    return None


def run_attempt(team: Dict[str, Any], case: Dict[str, Any],
                parsed: List[Dict[str, str]],
                judge: Callable[[str, str, str], Tuple[bool, str]]) -> Dict[str, Any]:
    run_id = scheduler.fire_team(team, case["message"], note="started by a test",
                                 source="test")
    if run_id is None:
        return {"run_id": None, "passed": False, "status": "not started",
                "criteria": [], "error": "the team could not be started",
                "cost": 0, "seconds": 0}
    limit = int_env("AGENTFORGE_RUN_DEADLINE_S", 900) + 120
    run = _wait_finished(run_id, limit)
    if run is None:
        return {"run_id": run_id, "passed": False, "status": "timed out",
                "criteria": [], "error": "the run did not finish in time",
                "cost": 0, "seconds": 0}
    status = run.get("status") or ""
    answer = run.get("answer") or ""
    seconds = round(float(run["finished"]) - float(run["created"]), 1)
    cost = float(run.get("estimated_cost_usd") or 0)
    if status != "done":
        return {"run_id": run_id, "passed": False, "status": status,
                "criteria": [], "error": f"the run ended as {status or 'failed'}",
                "cost": cost, "seconds": seconds}
    produced = _produced(run_id)
    results = []
    for c in parsed:
        ok, detail = crit_mod.evaluate(c, run, case["message"], answer,
                                       produced, judge)
        results.append({"criterion": c["raw"], "kind": c["kind"], "ok": ok,
                        "detail": detail})
    return {"run_id": run_id, "passed": all(r["ok"] for r in results),
            "status": status, "criteria": results, "cost": cost,
            "seconds": seconds}


def summarise(results: List[Dict[str, Any]], version: int,
              previous: Optional[Dict[str, Any]], started: float) -> Dict[str, Any]:
    passed = [r for r in results if r["passed"]]
    attempts = [a for r in results for a in r["attempts"]]
    summary: Dict[str, Any] = {
        "version": version,
        "cases": len(results),
        "passed": len(passed),
        "failed": len(results) - len(passed),
        "pass_rate": round(len(passed) / len(results), 3) if results else 0,
        "attempts": len(attempts),
        "cost": round(sum(a.get("cost") or 0 for a in attempts), 4),
        "seconds": round(time.time() - started, 1),
        "previous_id": None, "previous_pass_rate": None,
        "regressions": [], "fixed": [],
    }
    if previous:
        before = {r["case_id"]: r for r in previous.get("results", [])}
        summary["previous_id"] = previous["id"]
        summary["previous_pass_rate"] = previous["summary"].get("pass_rate")
        summary["previous_version"] = previous.get("version")
        for r in results:
            old = before.get(r["case_id"])
            if old is None:
                continue
            if old["passed"] and not r["passed"]:
                summary["regressions"].append(r["name"])
            if r["passed"] and not old["passed"]:
                summary["fixed"].append(r["name"])
    return summary


def should_notify(policy: str, status: str, summary: Dict[str, Any]) -> bool:
    """Whether a finished scheduled suite is worth a message. A suite that
    could not finish at all always is: silence there would hide the very
    thing the schedule exists to catch."""
    if status in ("failed", "interrupted"):
        return True
    if policy == "always":
        return True
    return bool(summary.get("failed") or summary.get("regressions"))


def notify_finished(team_id: str, test_run_id: str) -> None:
    """Tell the team's delivery URL how a scheduled suite went. Never
    raises: a dead receiver must not undo the suite's own result."""
    try:
        from ..runs import delivery
        team = teams_repo.get_team(team_id)
        run = repository.get_test_run(team_id, test_run_id)
        if not team or not run:
            return
        policy = (teams_repo.tests_schedule(team) or {}).get("notify", "failures")
        if should_notify(policy, run["status"], run["summary"]):
            delivery.deliver_test_run(team, run)
    except Exception:
        pass


def run_suite(team_id: str, test_run_id: str,
              judge: Optional[Callable[[str, str, str], Tuple[bool, str]]] = None,
              trigger: str = "manual") -> None:
    """Run every case, saving progress after each attempt so a page that is
    watching sees results arrive. Never raises: whatever happens, the suite
    ends in a final state."""
    started = time.time()
    results: List[Dict[str, Any]] = []
    status = "done"
    version = 0
    try:
        team = teams_repo.get_team(team_id)
        cases = repository.list_cases(team_id)
        if judge is None:
            judge = make_judge()
        run = repository.get_test_run(team_id, test_run_id)
        version = run["version"] if run else 0
        previous = repository.previous_finished(team_id, run["started"]) if run else None
        for case in cases:
            parsed = crit_mod.parse_all(case["criteria"])
            entry = {"case_id": case["id"], "name": case["name"],
                     "message": case["message"], "attempts": [],
                     "needed": needed(case["attempts"]), "passes": 0,
                     "passed": False}
            results.append(entry)
            for _ in range(max(1, int(case["attempts"]))):
                if repository.is_stopping(test_run_id):
                    status = "stopped"
                    break
                attempt = run_attempt(team, case, parsed, judge)
                entry["attempts"].append(attempt)
                entry["passes"] = sum(1 for a in entry["attempts"] if a["passed"])
                entry["passed"] = entry["passes"] >= entry["needed"]
                repository.save_progress(test_run_id, results)
            if status == "stopped":
                break
        # A case that did not get all its attempts has not passed.
        for e in results:
            if len(e["attempts"]) < max(1, next(
                    (c["attempts"] for c in cases if c["id"] == e["case_id"]), 1)):
                e["passed"] = False
        summary = summarise(results, version, previous, started)
    except Exception as e:
        status = "failed"
        summary = {"version": version, "error": str(e)[:300],
                   "cases": len(results)}
    summary["trigger"] = trigger
    repository.finish_test_run(test_run_id, status, summary, results)
    if trigger == "scheduled":
        notify_finished(team_id, test_run_id)


def start_suite(team_id: str, trigger: str = "manual") -> Optional[str]:
    """Begin a suite in the background. Returns its id, or None when this
    team already has one running."""
    if repository.active_test_run(team_id):
        return None
    team = teams_repo.get_team(team_id)
    version = teams_repo.snapshot_version(team_id, team["spec"], "tested")
    tid = repository.start_test_run(team_id, version)
    threading.Thread(target=run_suite, args=(team_id, tid, None, trigger),
                     daemon=True,
                     name=f"agentforge-tests-{tid}").start()
    return tid
