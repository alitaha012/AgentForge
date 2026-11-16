"""Request bodies for the auth endpoints."""
from __future__ import annotations

from pydantic import BaseModel


class CredsIn(BaseModel):
    username: str
    password: str


class ChangePwIn(BaseModel):
    current_password: str
    new_password: str
