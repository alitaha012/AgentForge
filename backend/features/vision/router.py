"""Camera awareness, server side: only the model files (no pictures ever arrive here)."""
from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse

from ..auth.dependencies import current_user
from . import models

router = APIRouter(prefix="/api/vision", tags=["vision"])


@router.get("/models")
def model_status(user: dict = Depends(current_user)) -> Dict[str, Any]:
    return models.status()


@router.post("/models/prepare")
def model_prepare(user: dict = Depends(current_user)) -> Dict[str, Any]:
    """Start the one-time download; poll GET /models until ready."""
    return models.prepare()


@router.get("/models/{name}")
def model_file(name: str, user: dict = Depends(current_user)) -> FileResponse:
    if name not in models.MODELS:
        raise HTTPException(404, "Unknown model.")
    if not models.ready(name):
        raise HTTPException(409, "That model is not downloaded yet.")
    return FileResponse(str(models.path(name)), media_type="application/octet-stream",
                        headers={"Cache-Control": "private, max-age=86400"})
