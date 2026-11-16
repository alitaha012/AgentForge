"""Kept so `uvicorn backend.main:app` still works.

The application itself is assembled in `backend/app.py`. Prefer
`uvicorn backend.app:app` in anything new.
"""
from __future__ import annotations

from .app import app, create_app  # noqa: F401
