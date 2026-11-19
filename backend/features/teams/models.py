from __future__ import annotations

from typing import Optional

from pydantic import BaseModel


class AgentEditIn(BaseModel):
    nickname: Optional[str] = None
    personality: Optional[str] = None
    memory_enabled: Optional[bool] = None
    model_tier: Optional[str] = None


class MemoryIn(BaseModel):
    content: str
