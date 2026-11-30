from __future__ import annotations

import asyncio
import logging
import os
import tempfile
import time
from pathlib import Path
from typing import Any, Dict

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile

from ..auth.dependencies import current_user
from ..workspace.uploads import MULTIPART, NO_MULTIPART
from . import gate, live, prosody as prosody_mod, service

_log = logging.getLogger("agentforge.voice")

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
                     prosody: str = Form(default=""),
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
        check_ms = 0
        if verify == "1":
            t0 = time.perf_counter()
            who = await asyncio.to_thread(gate.check, user["id"], str(tmp))
            check_ms = int((time.perf_counter() - t0) * 1000)
            if not gate.readable(who):
                _log.info("voice turn ignored (%s, score %s): check %d ms",
                          who.get("band"), who.get("score"), check_ms)
                return {"text": "", "language": "", "language_probability": 0.0,
                        "seconds": 0.0, "speaker": who, "ms": {"check": check_ms}}
        try:
            t1 = time.perf_counter()
            out = service.transcribe(str(tmp), language or None)
            words_ms = int((time.perf_counter() - t1) * 1000)
            out["ms"] = {"check": check_ms, "words": words_ms}
            _log.info("voice turn: check %d ms, words %d ms", check_ms, words_ms)
            if who is not None:
                out["speaker"] = who
            # opt-in (camera awareness): how the turn was spoken, as numbers only.
            # Only for a turn that was read and came from the owner (or is unchecked).
            if prosody == "1" and out.get("text") and (who is None or who.get("band") in ("match", "off")):
                out["prosody"] = await asyncio.to_thread(
                    prosody_mod.analyse_path, user["id"], str(tmp))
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
