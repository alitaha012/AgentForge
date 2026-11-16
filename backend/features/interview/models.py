"""Request bodies for the interview endpoints."""
from __future__ import annotations

from typing import Any, Dict, Optional

from pydantic import BaseModel


class ChatIn(BaseModel):
    session_id: str
    message: str


class ConfirmIn(BaseModel):
    spec: Optional[Dict[str, Any]] = None  # a user-edited spec wins if provided
