from __future__ import annotations

from typing import List, Optional

from pydantic import BaseModel, Field


class AgentEditIn(BaseModel):
    nickname: Optional[str] = None
    personality: Optional[str] = None
    memory_enabled: Optional[bool] = None
    model_tier: Optional[str] = None
    role: Optional[str] = None
    system_prompt: Optional[str] = None
    toolsets: Optional[List[str]] = None
    skills: Optional[List[str]] = None
    reasoning: Optional[str] = None
    timeout_s: Optional[int] = None
    model: Optional[str] = None
    provider: Optional[str] = None
    active: Optional[bool] = None
    department: Optional[str] = None


class CloneAgentIn(BaseModel):
    name: str = ""
    nickname: str = ""


class ProjectIn(BaseModel):
    project: str = ""


class CloneTeamIn(BaseModel):
    name: str


class MemberIn(BaseModel):
    role: str


class ActiveIn(BaseModel):
    active: bool


class MemoryIn(BaseModel):
    content: str


class AskIn(BaseModel):
    message: str = Field(..., min_length=1, max_length=4000)
    # How long to wait for the answer, in seconds.
    wait: int = Field(55, ge=1, le=110)


class WebhookMessageIn(BaseModel):
    # Optional even here: the trigger endpoint accepts this body to let a
    # caller override the message for one particular call, but a webhook
    # ping with no body at all (many external systems send none) must
    # still work -- it falls back to the team's saved webhook_message,
    # and from there to the team's own goal.
    message: Optional[str] = None


class DeliveryIn(BaseModel):
    # Empty / missing url means "turn result delivery off".
    url: Optional[str] = None
