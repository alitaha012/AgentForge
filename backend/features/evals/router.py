from __future__ import annotations

from typing import Any, Dict, List

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from ..auth.dependencies import current_user
from ..runs import repository as runs_repo
from ..teams import repository as teams_repo
from . import criteria as crit_mod
from . import schedule as sched_mod
from . import repository, runner

# Mounted by the teams router, which supplies the /api/teams/{team_id} part.
router = APIRouter(tags=["tests"])

DEFAULT_CRITERION = "The answer fully addresses the request and contains no errors."


class CaseIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    message: str = Field(min_length=1, max_length=4000)
    criteria: List[str] = []
    attempts: int = Field(default=1, ge=1, le=5)


class FromRunIn(BaseModel):
    run_id: str
    name: str = Field(default="", max_length=80)
    criteria: List[str] = []
    attempts: int = Field(default=1, ge=1, le=5)


class TestsScheduleIn(BaseModel):
    enabled: bool = False
    hour: int = 7
    minute: int = 0
    days: List[int] = []
    notify: str = "failures"


def _team(team_id: str, user: dict) -> dict:
    team = teams_repo.get_team(team_id, user["id"])
    if not team:
        raise HTTPException(404, "No such team.")
    return team


def _clean(criteria: List[str]) -> List[str]:
    try:
        parsed = crit_mod.parse_all(criteria)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return [p["raw"] for p in parsed]


@router.get("/tests")
def overview(team_id: str, user: dict = Depends(current_user)) -> Dict[str, Any]:
    team = _team(team_id, user)
    return {"cases": repository.list_cases(team_id),
            "runs": repository.list_test_runs(team_id, 5),
            "active": repository.active_test_run(team_id),
            "version": teams_repo.current_version(team_id, team["spec"]),
            "max_cases": repository.MAX_CASES,
            "max_attempts": runner.max_attempts_per_suite()}


@router.post("/tests/cases", status_code=201)
def add_case(team_id: str, body: CaseIn,
             user: dict = Depends(current_user)) -> Dict[str, Any]:
    _team(team_id, user)
    if repository.count_cases(team_id) >= repository.MAX_CASES:
        raise HTTPException(400, f"A team can have at most {repository.MAX_CASES} tests.")
    cid = repository.create_case(team_id, body.name.strip(), body.message.strip(),
                                 _clean(body.criteria), body.attempts)
    return repository.get_case(team_id, cid)


@router.post("/tests/cases/from-run", status_code=201)
def case_from_run(team_id: str, body: FromRunIn,
                  user: dict = Depends(current_user)) -> Dict[str, Any]:
    """Turn something that was just tried by hand into a repeatable test."""
    _team(team_id, user)
    run = runs_repo.get_run(body.run_id, user["id"])
    if not run or run.get("team_id") != team_id:
        raise HTTPException(404, "No such run.")
    if repository.count_cases(team_id) >= repository.MAX_CASES:
        raise HTTPException(400, f"A team can have at most {repository.MAX_CASES} tests.")
    message = (run.get("message") or "").strip()
    if not message:
        raise HTTPException(400, "That run has no message to test.")
    defaulted = not [c for c in body.criteria if c.strip()]
    criteria = [DEFAULT_CRITERION] if defaulted else _clean(body.criteria)
    name = body.name.strip() or message[:60]
    cid = repository.create_case(team_id, name, message[:4000], criteria,
                                 body.attempts)
    out = repository.get_case(team_id, cid)
    out["default_criteria"] = defaulted
    return out


@router.patch("/tests/cases/{case_id}")
def edit_case(team_id: str, case_id: str, body: CaseIn,
              user: dict = Depends(current_user)) -> Dict[str, Any]:
    _team(team_id, user)
    ok = repository.update_case(team_id, case_id, body.name.strip(),
                                body.message.strip(), _clean(body.criteria),
                                body.attempts)
    if not ok:
        raise HTTPException(404, "No such test.")
    return repository.get_case(team_id, case_id)


@router.delete("/tests/cases/{case_id}")
def remove_case(team_id: str, case_id: str,
                user: dict = Depends(current_user)) -> Dict[str, Any]:
    _team(team_id, user)
    if not repository.delete_case(team_id, case_id):
        raise HTTPException(404, "No such test.")
    return {"ok": True}


@router.post("/tests/run", status_code=202)
def run_tests(team_id: str, user: dict = Depends(current_user)) -> Dict[str, Any]:
    _team(team_id, user)
    cases = repository.list_cases(team_id)
    if not cases:
        raise HTTPException(400, "Add at least one test first.")
    cap = runner.max_attempts_per_suite()
    total = runner.total_attempts(cases)
    if total > cap:
        raise HTTPException(
            400, f"These tests would make {total} runs; the limit is {cap} per "
                 f"suite. Remove a test or lower its attempts.")
    tid = runner.start_suite(team_id)
    if tid is None:
        raise HTTPException(409, "The tests are already running for this team.")
    return {"test_run_id": tid, "runs": total}


@router.get("/tests/runs")
def list_runs(team_id: str, user: dict = Depends(current_user)) -> Dict[str, Any]:
    _team(team_id, user)
    return {"runs": repository.list_test_runs(team_id, 20)}


@router.get("/tests/runs/{test_run_id}")
def get_run(team_id: str, test_run_id: str,
            user: dict = Depends(current_user)) -> Dict[str, Any]:
    _team(team_id, user)
    run = repository.get_test_run(team_id, test_run_id)
    if not run:
        raise HTTPException(404, "No such test run.")
    return run


@router.post("/tests/runs/{test_run_id}/stop")
def stop_run(team_id: str, test_run_id: str,
             user: dict = Depends(current_user)) -> Dict[str, Any]:
    _team(team_id, user)
    if not repository.get_test_run(team_id, test_run_id):
        raise HTTPException(404, "No such test run.")
    return {"ok": repository.request_stop(test_run_id)}


# ---- scheduled runs ---------------------------------------------------------

def _schedule_view(team: dict) -> Dict[str, Any]:
    out = sched_mod.normalize(teams_repo.tests_schedule(team))
    out["delivery_configured"] = bool(team.get("delivery_url"))
    return out


@router.get("/tests/schedule")
def get_schedule(team_id: str, user: dict = Depends(current_user)) -> Dict[str, Any]:
    return _schedule_view(_team(team_id, user))


@router.patch("/tests/schedule")
def set_schedule(team_id: str, body: TestsScheduleIn,
                 user: dict = Depends(current_user)) -> Dict[str, Any]:
    """Run the saved tests on a timetable. Results go to the team's
    delivery URL; without one they are still kept in the test history."""
    _team(team_id, user)
    if body.notify not in sched_mod.NOTIFY_CHOICES:
        raise HTTPException(400, "notify must be one of: "
                                 + ", ".join(sched_mod.NOTIFY_CHOICES))
    if body.enabled and not repository.count_cases(team_id):
        raise HTTPException(400, "Add at least one test before scheduling them.")
    teams_repo.set_tests_schedule(team_id, sched_mod.normalize(body.model_dump()))
    return _schedule_view(teams_repo.get_team(team_id, user["id"]))


# ---- version history --------------------------------------------------------

@router.get("/versions")
def versions(team_id: str, user: dict = Depends(current_user)) -> Dict[str, Any]:
    team = _team(team_id, user)
    return {"versions": teams_repo.list_versions(team_id),
            "current": teams_repo.current_version(team_id, team["spec"])}


@router.post("/versions/{version}/restore")
def restore(team_id: str, version: int,
            user: dict = Depends(current_user)) -> Dict[str, Any]:
    _team(team_id, user)
    if repository.active_test_run(team_id):
        raise HTTPException(409, "Wait for the running tests to finish first.")
    if teams_repo.restore_version(team_id, version) is None:
        raise HTTPException(404, "No such version.")
    return {"ok": True, "restored": version}
