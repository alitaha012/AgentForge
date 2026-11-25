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
