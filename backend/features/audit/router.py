from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter, Depends

from ..auth import repository as accounts
from ..auth.dependencies import current_user
from . import repository

router = APIRouter(prefix="/api/audit", tags=["audit"])


@router.get("")
def events(limit: int = 100, team_id: str = "", action: str = "",
           before: int = 0, everything: bool = False,
           user: dict = Depends(current_user)) -> Dict[str, Any]:
    """Your own actions and everything anyone did to teams you own. Admins can
    pass everything=true to see all accounts."""
    return {"events": repository.list_events(
        user["id"], accounts.is_admin(user["id"]), limit, team_id, action,
        before, everything)}
