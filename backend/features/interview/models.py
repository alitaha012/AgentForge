from __future__ import annotations

from typing import Any, Dict, Optional

from pydantic import BaseModel

class ChatIn(BaseModel):
    session_id: str
    message: str
    awareness: Optional[Dict[str, Any]] = None
    voice: bool = False

class ConfirmIn(BaseModel):
    spec: Optional[Dict[str, Any]] = None
