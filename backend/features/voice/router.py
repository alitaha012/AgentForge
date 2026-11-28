from __future__ import annotations

import os
import tempfile
from pathlib import Path
from typing import Any, Dict

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile

from ..auth.dependencies import current_user
from ..workspace.uploads import MULTIPART, NO_MULTIPART
from . import gate, live, service

router = APIRouter(prefix="/api/voice", tags=["voice"])


@router.get("")
def voice_status(user: dict = Depends(current_user)) -> Dict[str, Any]:
    return {"available": service.available(), "model": service.model_name(),
            "install": "" if service.available() else service.how_to_install(),
            "live": live.settings()}


@router.post("/narrate")
def narrate(body: Dict[str, Any],
            user: dict = Depends(current_user)) -> Dict[str, Any]:
    events = body.get("events") or []
    if not isinstance(events, list):
        raise HTTPException(400, "events must be a list")
    return {"lines": live.narrate_all(events[:200])}


async def transcribe(clip: UploadFile = File(...),
                     language: str = Form(default=""),
                     verify: str = Form(default=""),
                     user: dict = Depends(current_user)) -> Dict[str, Any]:
    if not service.available():
        raise HTTPException(501, service.how_to_install())

    suffix = Path(clip.filename or "clip.webm").suffix or ".webm"
    tmp = Path(tempfile.gettempdir()) / f"af-voice-{os.urandom(6).hex()}{suffix}"
    try:
        tmp.write_bytes(await clip.read())
        if tmp.stat().st_size == 0:
            raise HTTPException(400, "the recording was empty")
        who = None
        if verify == "1":
            who = await asyncio.to_thread(gate.check, user["id"], str(tmp))
            if not gate.readable(who):
                return {"text": "", "language": "", "language_probability": 0.0,
                        "seconds": 0.0, "speaker": who}
        try:
            out = service.transcribe(str(tmp), language or None)
            if who is not None:
                out["speaker"] = who
            return out
        except HTTPException:
            raise
        except Exception as e:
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
