from __future__ import annotations

from typing import Any, Dict, Optional

from pydantic import BaseModel


class ChatIn(BaseModel):
    session_id: str
    message: str
    # camera awareness: cue names and strengths only; the words are written on the server
    awareness: Optional[Dict[str, Any]] = None


class ConfirmIn(BaseModel):
    spec: Optional[Dict[str, Any]] = None
