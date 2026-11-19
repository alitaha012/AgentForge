from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException

from ...config import ENV_FILE
from ...container import ORCHESTRATOR, RUNTIME
from ...runtimes import profiles
from ..auth import repository as accounts
from ..auth.dependencies import current_user
from ..teams import repository as teams_repo
from ..tools.registry import REGISTRY

router = APIRouter(prefix="/api", tags=["system"])


@router.get("/status")
def status(user: dict = Depends(current_user)) -> Dict[str, Any]:
    return {
        "runtime": RUNTIME.health(),
        "env_file": ENV_FILE or "",
        "orchestrator": {"name": ORCHESTRATOR.name, "ok": True},
        "tools": [
            {"name": n, "description": REGISTRY.get(n).description,
             "requires": REGISTRY.get(n).requires}
            for n in REGISTRY.tool_names()
        ],
        "missing_credentials": REGISTRY.missing_credentials(
            set(REGISTRY.tool_names())),
        "teams": teams_repo.list_teams(user["id"]),
        "username": user["username"],
        "is_admin": accounts.is_admin(user["id"]),
        "profiles": profiles.status(user["username"]),
    }


@router.get("/diagnose")
def diagnose(user: dict = Depends(current_user)) -> Dict[str, Any]:
    if not hasattr(RUNTIME, "probe"):
        raise HTTPException(400, "This runtime cannot be probed.")
    first = RUNTIME.probe()
    second = RUNTIME.probe()
    health = RUNTIME.health()
    overhead = min(first["ms"], second["ms"])
    real = health.get("median_call_ms")
    return {
        "trivial_call_ms": {"first": first["ms"], "second": second["ms"]},
        "overhead_ms": overhead,
        "median_real_call_ms": real,
        "thinking_ms": (real - overhead) if (real and real > overhead) else None,
        "verdict": (
            "Most of the wait is startup, not the model. A persistent "
            "transport (hermes proxy) is the fix; prompt tuning will not help."
            if overhead and real and overhead > real * 0.5 else
            "Most of the wait is the model thinking. Lower the reasoning "
            "effort or use a smaller model for this role."
            if real else
            "Run a few turns first, then call this again for a comparison."),
    }
