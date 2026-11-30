from __future__ import annotations

from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from ..auth.dependencies import current_user
from .. import audit
from ..auth import repository as accounts
from ..awareness import context as awareness
from ..teams import access
from ..teams import repository as teams_repo
from ..teams.schema import LEARNING_MODES, TeamSpec, WORKFLOWS
from ...config import int_env
from ...runtimes.hermes import cancel_process
from . import approvals, compare, feedback, limits, repository, scheduler, service

router = APIRouter(tags=["runs"])


class RunIn(BaseModel):
    message: str
    # Structured camera/voice cues for this message; the server writes the text.
    awareness: Optional[Dict[str, Any]] = None


class ReplayIn(BaseModel):
    message: Optional[str] = None
    version: Optional[int] = None


class DecisionIn(BaseModel):
    approve: bool
    note: str = ""
    instruction: str = ""


@router.post("/api/teams/{team_id}/run")
def run_team(team_id: str, body: RunIn,
             user: dict = Depends(current_user)) -> StreamingResponse:
    team, role = access.require(team_id, user, "operator")
    if not teams_repo.is_active(team):
        raise HTTPException(409, "This team is switched off. Turn it on to run it.")
    spec = TeamSpec.model_validate(team["spec"])
    history = repository.recent_turns(
        team_id, user["id"], int_env("AGENTFORGE_CHAT_HISTORY", 6))
    run_id = repository.start_run(team_id, body.message, user["id"])
    repository.tag_run(run_id, spec_version=teams_repo.snapshot_version(
        team_id, team["spec"], "before a run"))
    # An operator works inside the owner's company: the owner's folder,
    # connectors and profile are used, and the run is recorded under the
    # person who started it.
    owner = user if role == "owner" else (
        accounts.get_user(team["user_id"]) or user)
    return service.stream_run(spec, body.message, owner, run_id, team["name"],
                              history=history,
                              context=awareness.section(body.awareness))


@router.post("/api/runs/{run_id}/replay")
def replay_run(run_id: str, body: ReplayIn,
               user: dict = Depends(current_user)) -> Dict[str, Any]:
    """Run an earlier request again as a new run, optionally with the request
    reworded or with an older saved version of the team. Starts in the
    background and returns the new run's id; nothing is carried over from
    the old run, so the two can be compared fairly."""
    old = repository.get_run(run_id, user["id"])
    if not old:
        raise HTTPException(404, "unknown run")
    team = teams_repo.get_team(old["team_id"], user["id"])
    if not team:
        raise HTTPException(404, "That run's team no longer exists.")
    if not teams_repo.is_active(team):
        raise HTTPException(409, "That team is switched off. Turn it on to run it.")
    message = (body.message if body.message is not None
               else old["message"] or "").strip()
    if not message:
        raise HTTPException(400, "There is nothing to run.")
    version = body.version
    if version is not None:
        saved = teams_repo.get_version(team["id"], version)
        if not saved:
            raise HTTPException(404, "unknown version")
        team = {**team, "spec": saved["spec"]}
    else:
        version = teams_repo.snapshot_version(team["id"], team["spec"],
                                              "before a replay")
    try:
        TeamSpec.model_validate(team["spec"])
    except Exception:
        raise HTTPException(400, "That version of the team can no longer run.")
    new_id = scheduler.fire_team(
        team, message, note=f"replay of {run_id}", source="replay",
        replay_of=run_id, spec_version=version)
    if not new_id:
        raise HTTPException(500, "Could not start the replay.")
    return {"run_id": new_id, "replay_of": run_id, "version": version}


@router.get("/api/runs/compare")
def compare_runs(a: str, b: str,
                 user: dict = Depends(current_user)) -> Dict[str, Any]:
    for rid in (a, b):
        if repository.run_owner(rid) != user["id"]:
            raise HTTPException(404, "No such run.")
    return compare.compare(a, b)


@router.post("/api/runs/{run_id}/resume")
def resume_run(run_id: str,
               user: dict = Depends(current_user)) -> StreamingResponse:
    old = repository.get_run(run_id, user["id"])
    if not old:
        raise HTTPException(404, "unknown run")
    team = teams_repo.get_team(old["team_id"], user["id"])
    if not team:
        raise HTTPException(404, "unknown team")
    spec = TeamSpec.model_validate(team["spec"])
    new_id = repository.start_run(old["team_id"], old["message"], user["id"])
    reused = repository.copy_steps(run_id, new_id)
    return service.stream_run(
        spec, old["message"], user, new_id, team["name"],
        note=f"resumed from {run_id}: {reused} finished step(s) carried over")


@router.get("/api/runs")
def list_runs(user: dict = Depends(current_user)) -> Dict[str, Any]:
    return {"runs": repository.list_runs(user["id"])}


class FeedbackIn(BaseModel):
    rating: int
    comment: str = ""


@router.post("/api/runs/{run_id}/feedback")
def rate_run(run_id: str, body: FeedbackIn,
             user: dict = Depends(current_user)) -> Dict[str, Any]:
    """Say whether a run was good. The comment is shown to the team's
    supervisor on its next runs."""
    access.require_run(run_id, user, "viewer")
    if body.rating not in (1, -1):
        raise HTTPException(422, "rating must be 1 (good) or -1 (not good).")
    run = repository.get_run(run_id) or {}
    team = teams_repo.get_team(run.get("team_id") or "") if run.get("team_id") else None
    review = bool(team) and TeamSpec.model_validate(team["spec"]).learning == "review"
    # In review mode, words wait for the owner before the team may use them.
    status = "pending" if review and (body.comment or "").strip() else "approved"
    feedback.save(run_id, run.get("team_id") or "", user["id"], body.rating,
                  body.comment, status=status)
    audit.record(user, "run.feedback", target=run_id,
                 detail="good" if body.rating > 0 else "not good",
                 team_id=run.get("team_id") or "")
    return {"saved": True, "feedback": feedback.get(run_id),
            "waiting_for_review": status == "pending"}


@router.get("/api/runs/{run_id}/feedback")
def run_feedback(run_id: str,
                 user: dict = Depends(current_user)) -> Dict[str, Any]:
    access.require_run(run_id, user, "viewer")
    return {"feedback": feedback.get(run_id)}


@router.get("/api/teams/{team_id}/feedback")
def team_feedback(team_id: str,
                  user: dict = Depends(current_user)) -> Dict[str, Any]:
    access.require(team_id, user, "viewer")
    return feedback.summary(team_id)


@router.post("/api/runs/{run_id}/cancel")
def cancel_run(run_id: str,
               user: dict = Depends(current_user)) -> Dict[str, Any]:
    access.require_run(run_id, user, "operator")
    flagged = repository.request_cancel(run_id)
    killed = cancel_process(run_id)
    if not flagged and not killed:
        return {"ok": False, "detail": "This run has already finished."}
    return {"ok": True}


@router.get("/api/runs/{run_id}/trace")
def trace(run_id: str, user: dict = Depends(current_user)) -> Dict[str, Any]:
    access.require_run(run_id, user, "viewer")
    return {"run_id": run_id, "trace": repository.get_trace(run_id)}


@router.get("/api/runs/{run_id}/approvals")
def run_approvals(run_id: str,
                  user: dict = Depends(current_user)) -> Dict[str, Any]:
    access.require_run(run_id, user, "viewer")
    return {"approvals": approvals.for_run(run_id)}


@router.get("/api/approvals/pending")
def pending_approvals(user: dict = Depends(current_user)) -> Dict[str, Any]:
    """Everything still waiting on this user, so a reloaded page can show
    the decision a paused run is blocked on."""
    return {"approvals": approvals.pending_for_user(user["id"])}


@router.post("/api/approvals/{approval_id}/decide")
def decide_approval(approval_id: str, body: DecisionIn,
                    user: dict = Depends(current_user)) -> Dict[str, Any]:
    row = approvals.get(approval_id) or {}
    done = approvals.decide(approval_id, user["id"], body.approve,
                            body.note, body.instruction)
    if done is None:
        raise HTTPException(404, "No such approval request.")
    _run = repository.get_run(row.get("run_id", "")) or {}
    audit.record(user, "approval.approved" if body.approve else "approval.rejected",
                 team_id=_run.get("team_id", ""), target=row.get("agent", ""),
                 detail=(body.note or "")[:200], status=200 if done else 409)
    if not done:
        raise HTTPException(409, "That request was already answered or has expired.")
    return {"ok": True, "status": "approved" if body.approve else "rejected"}


class LimitsIn(BaseModel):
    max_run_seconds: int = Field(default=0, ge=0, le=7200)
    max_model_calls: int = Field(default=0, ge=0, le=1000)
    max_run_tokens: int = Field(default=0, ge=0, le=50_000_000)
    max_run_cost_usd: float = Field(default=0.0, ge=0, le=10_000)


def _limits_view(team: dict) -> dict:
    main = TeamSpec.model_validate(team["spec"]).main_agent
    d = limits.Limits.defaults()
    return {"set": {f: getattr(main, f) for f in limits.FIELDS},
            "defaults": {"max_run_seconds": d.seconds, "max_model_calls": d.calls,
                         "max_run_tokens": d.tokens, "max_run_cost_usd": d.cost}}


@router.get("/api/teams/{team_id}/limits")
def get_limits(team_id: str, user: dict = Depends(current_user)) -> dict:
    team = teams_repo.get_team(team_id, user["id"])
    if not team:
        raise HTTPException(404, "unknown team")
    return _limits_view(team)


@router.put("/api/teams/{team_id}/limits")
def set_limits(team_id: str, body: LimitsIn,
               user: dict = Depends(current_user)) -> dict:
    """0 on any field means 'use the server default'."""
    team = teams_repo.get_team(team_id, user["id"])
    if not team:
        raise HTTPException(404, "unknown team")
    spec = TeamSpec.model_validate(team["spec"])
    for f in limits.FIELDS:
        setattr(spec.main_agent, f, getattr(body, f))
    teams_repo.update_team_spec(team_id, spec.model_dump(by_alias=True),
                                note="run limits changed")
    return _limits_view(teams_repo.get_team(team_id, user["id"]))


class WorkflowIn(BaseModel):
    workflow: str


@router.get("/api/teams/{team_id}/workflow")
def get_workflow(team_id: str, user: dict = Depends(current_user)) -> dict:
    team = teams_repo.get_team(team_id, user["id"])
    if not team:
        raise HTTPException(404, "unknown team")
    return {"workflow": TeamSpec.model_validate(team["spec"]).workflow,
            "options": list(WORKFLOWS)}


@router.put("/api/teams/{team_id}/workflow")
def set_workflow(team_id: str, body: WorkflowIn,
                 user: dict = Depends(current_user)) -> dict:
    """auto, sequential or parallel: how the supervisor sends work out."""
    team = teams_repo.get_team(team_id, user["id"])
    if not team:
        raise HTTPException(404, "unknown team")
    if (body.workflow or "").strip().lower() not in WORKFLOWS:
        raise HTTPException(400, "workflow must be one of: " + ", ".join(WORKFLOWS))
    spec = TeamSpec.model_validate(team["spec"])
    spec.workflow = body.workflow.strip().lower()
    teams_repo.update_team_spec(team_id, spec.model_dump(by_alias=True),
                                note=f"workflow set to {spec.workflow}")
    return {"workflow": spec.workflow, "options": list(WORKFLOWS)}


class LearningIn(BaseModel):
    mode: str


class LessonIn(BaseModel):
    status: str
    comment: Optional[str] = None


def _learning_view(team: dict) -> dict:
    spec = TeamSpec.model_validate(team["spec"])
    return {"mode": spec.learning, "options": list(LEARNING_MODES),
            "pending": feedback.pending_count(team["id"]),
            "lessons": feedback.lessons(team["id"])}


@router.get("/api/teams/{team_id}/learning")
def get_learning(team_id: str, user: dict = Depends(current_user)) -> dict:
    team = teams_repo.get_team(team_id, user["id"])
    if not team:
        raise HTTPException(404, "unknown team")
    return _learning_view(team)


@router.put("/api/teams/{team_id}/learning")
def set_learning(team_id: str, body: LearningIn,
                 user: dict = Depends(current_user)) -> dict:
    """auto: feedback is used right away. review: it waits for the owner."""
    team = teams_repo.get_team(team_id, user["id"])
    if not team:
        raise HTTPException(404, "unknown team")
    mode = (body.mode or "").strip().lower()
    if mode not in LEARNING_MODES:
        raise HTTPException(400, "mode must be one of: " + ", ".join(LEARNING_MODES))
    spec = TeamSpec.model_validate(team["spec"])
    spec.learning = mode
    teams_repo.update_team_spec(team_id, spec.model_dump(by_alias=True),
                                note=f"learning set to {mode}")
    return _learning_view(teams_repo.get_team(team_id, user["id"]))


@router.patch("/api/teams/{team_id}/lessons/{run_id}")
def decide_lesson(team_id: str, run_id: str, body: LessonIn,
                  user: dict = Depends(current_user)) -> dict:
    """Approve or reject one piece of feedback, optionally rewording it."""
    team = teams_repo.get_team(team_id, user["id"])
    if not team:
        raise HTTPException(404, "unknown team")
    if body.status not in feedback.STATUSES:
        raise HTTPException(400, "status must be one of: " + ", ".join(feedback.STATUSES))
    row = feedback.decide(team_id, run_id, body.status, body.comment)
    if not row:
        raise HTTPException(404, "no such feedback on this team")
    return {"lesson": row, "pending": feedback.pending_count(team_id)}
