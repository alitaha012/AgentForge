"""The instance at a glance: who exists, what they built, what is running."""
from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException

from ...integrations import mirror
from ...security import ratelimit, trust
from ..auth import repository as accounts
from ..auth.dependencies import current_admin
from ..runs import repository as runs_repo
from . import repository

router = APIRouter(prefix="/api/admin", tags=["admin"])


@router.get("/overview")
def overview(user: dict = Depends(current_admin)) -> Dict[str, Any]:
    return {
        "stats": repository.stats(),
        "users": repository.users(),
        "teams": repository.teams(),
        "runs": repository.runs(60),
        "mirror": mirror.status(),
        "lockouts": ratelimit.lockouts(),
    }


@router.get("/runs/{run_id}/trace")
def trace(run_id: str, user: dict = Depends(current_admin)) -> Dict[str, Any]:
    return {"run_id": run_id, "trace": runs_repo.get_trace(run_id)}


@router.post("/users/{target}/toolsets")
def set_toolsets(target: str, body: Dict[str, Any],
                 user: dict = Depends(current_admin)) -> Dict[str, Any]:
    """Widen or narrow what one account may grant its agents.

    Pass {"toolsets": [...]} to set it, or {"toolsets": null} to put the
    account back on the default policy.
    """
    names = body.get("toolsets", None)
    if names is not None and not isinstance(names, list):
        raise HTTPException(400, "toolsets must be a list, or null")
    accounts.set_allowed_toolsets(target, names)
    return {"user_id": target,
            "allowed": sorted(accounts.allowed_toolsets(target)
                              or trust.default_policy())}
