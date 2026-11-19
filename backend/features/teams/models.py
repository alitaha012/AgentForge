"""Request bodies for the team and agent endpoints."""
from __future__ import annotations

from typing import Optional

from pydantic import BaseModel


class AgentEditIn(BaseModel):
    nickname: Optional[str] = None
    personality: Optional[str] = None
    memory_enabled: Optional[bool] = None
    # "capable" or "cheap" -- which model this one agent runs on. Validated
    # by the spec, not here, so there is one definition of a valid tier.
    model_tier: Optional[str] = None


class MemoryIn(BaseModel):
    content: str
