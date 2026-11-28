"""Voice ID: enrol the owner's voice, check a clip against it.

One voiceprint per signed-in user. The recordings are decoded, measured and
thrown away; only the vector is stored (see voiceprints.py).
"""
from __future__ import annotations

import asyncio
import os
import tempfile
from pathlib import Path
from typing import Any, Dict

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel

from ..auth.dependencies import current_user
from ..workspace.uploads import MULTIPART, NO_MULTIPART
from . import gate, speaker, voiceprints

router = APIRouter(prefix="/api/voice/id", tags=["voice-id"])

MAX_CLIP_BYTES = 5_000_000


class LevelIn(BaseModel):
    level: str


def _need_engine() -> None:
    if not speaker.available():
        raise HTTPException(501, speaker.how_to_install())


def _status(user: dict) -> Dict[str, Any]:
    row = voiceprints.get(user["id"])
    out = voiceprints.view(row)
    out.update({"available": speaker.available(),
                "install": "" if speaker.available() else speaker.how_to_install(),
                "model_ready": speaker.model_ready(),
                "model": speaker.model_name(),
                "levels": {k: v for k, v in speaker.THRESHOLDS.items()},
                "threshold": speaker.threshold(out["strictness"])})
    return out


async def _clip_pcm(clip: UploadFile):
    data = await clip.read(MAX_CLIP_BYTES + 1)
    if not data:
        raise HTTPException(400, "the recording was empty")
    if len(data) > MAX_CLIP_BYTES:
        raise HTTPException(413, "that recording is too long; keep it to a few seconds")
    suffix = Path(clip.filename or "clip.webm").suffix or ".webm"
    tmp = Path(tempfile.gettempdir()) / f"af-vid-{os.urandom(6).hex()}{suffix}"
    try:
        tmp.write_bytes(data)
        try:
            return await asyncio.to_thread(speaker.load_clip, str(tmp))
        except Exception as e:
            raise HTTPException(400, "that recording could not be read: "
                                + str(e)[:120]) from e
    finally:
        tmp.unlink(missing_ok=True)


def _model_error(e: Exception) -> HTTPException:
    return HTTPException(503, str(e)[:300])


@router.get("")
def voice_id_status(user: dict = Depends(current_user)) -> Dict[str, Any]:
    return _status(user)


async def enroll(clip: UploadFile = File(...),
                 user: dict = Depends(current_user)) -> Dict[str, Any]:
    """Add one enrolment clip. A clip that is too short, quiet or loud is
    refused with the reason, and nothing is stored."""
    _need_engine()
    pcm = await _clip_pcm(clip)
    why = speaker.check_clip(pcm)
    if why:
        return {"ok": False, "reason": why, **_status(user)}
    try:
        vec = await asyncio.to_thread(speaker.embed, pcm)
    except ValueError as e:
        return {"ok": False, "reason": str(e), **_status(user)}
    except Exception as e:
        raise _model_error(e) from e
    voiceprints.add_sample(user["id"], speaker.model_name(), vec)
    return {"ok": True, "reason": "", **_status(user)}


async def verify(clip: UploadFile = File(...),
                 user: dict = Depends(current_user)) -> Dict[str, Any]:
    """Score a clip against this user's voiceprint (for the "test it" step)."""
    _need_engine()
    row = voiceprints.get(user["id"])
    if not voiceprints.enrolled(row):
        raise HTTPException(409, "enrol your voice first")
    pcm = await _clip_pcm(clip)
    try:
        return await asyncio.to_thread(
            speaker.verify, pcm, row["vectors"], row.get("strictness") or "normal")
    except Exception as e:
        raise _model_error(e) from e


@router.get("/recent")
def recent(user: dict = Depends(current_user)) -> Dict[str, Any]:
    return {"checks": gate.recent(user["id"])}


def enroll_unavailable() -> Dict[str, Any]:
    raise HTTPException(501, NO_MULTIPART)


router.post("/enroll")(enroll if MULTIPART else enroll_unavailable)
router.post("/verify")(verify if MULTIPART else enroll_unavailable)


@router.put("/strictness")
def set_strictness(body: LevelIn, user: dict = Depends(current_user)) -> Dict[str, Any]:
    if body.level not in speaker.THRESHOLDS:
        raise HTTPException(400, "level must be one of: " + ", ".join(speaker.THRESHOLDS))
    if not voiceprints.set_strictness(user["id"], body.level):
        raise HTTPException(409, "enrol your voice first")
    return _status(user)


@router.delete("")
def forget(user: dict = Depends(current_user)) -> Dict[str, Any]:
    voiceprints.delete(user["id"])
    gate.forget(user["id"])
    return _status(user)
