"""Dictation. The audio never leaves this machine."""
from __future__ import annotations

import os
import tempfile
from pathlib import Path
from typing import Any, Dict

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile

from ..auth.dependencies import current_user
from ..workspace.uploads import MULTIPART, NO_MULTIPART
from . import service

router = APIRouter(prefix="/api/voice", tags=["voice"])


@router.get("")
def voice_status(user: dict = Depends(current_user)) -> Dict[str, Any]:
    """Whether dictation will work, so the interface can say so up front."""
    return {"available": service.available(), "model": service.model_name(),
            "install": "" if service.available() else service.how_to_install()}


async def transcribe(clip: UploadFile = File(...),
                     language: str = Form(default=""),
                     user: dict = Depends(current_user)) -> Dict[str, Any]:
    """Turn a recording into text.

    The recording goes to a temporary file rather than a workspace. A
    dictated sentence is a way of typing, and nobody expects every spoken
    message to leave an audio file behind for their agents to trip over.
    """
    if not service.available():
        raise HTTPException(501, service.how_to_install())

    suffix = Path(clip.filename or "clip.webm").suffix or ".webm"
    tmp = Path(tempfile.gettempdir()) / f"af-voice-{os.urandom(6).hex()}{suffix}"
    try:
        tmp.write_bytes(await clip.read())
        if tmp.stat().st_size == 0:
            raise HTTPException(400, "the recording was empty")
        try:
            return service.transcribe(str(tmp), language or None)
        except HTTPException:
            raise
        except Exception as e:
            # The usual first-run failure is the model download, which is the
            # one moment this feature needs the network. Say which it was.
            low = str(e).lower()
            hint = ("The speech model could not be downloaded. The first "
                    "recording needs internet once; after that it is local."
                    if "connect" in low or "403" in str(e) or "resolve" in low
                    else str(e)[:300])
            raise HTTPException(503, hint) from e
    finally:
        tmp.unlink(missing_ok=True)


def transcribe_unavailable() -> Dict[str, Any]:
    raise HTTPException(501, NO_MULTIPART)


router.post("")(transcribe if MULTIPART else transcribe_unavailable)
