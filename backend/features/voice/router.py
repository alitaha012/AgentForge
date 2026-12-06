"""Voice endpoints: transcribe a clip and speak a reply."""
from __future__ import annotations

import asyncio
import logging
import os
import tempfile
import time
from pathlib import Path
from typing import Any, Dict

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel

from ..auth.dependencies import current_user
from ..workspace.uploads import MULTIPART, NO_MULTIPART
from . import gate, live, metrics, prosody as prosody_mod, service, tts, turn

_log = logging.getLogger("agentforge.voice")

router = APIRouter(prefix="/api/voice", tags=["voice"])

@router.get("/metrics")
def voice_metrics(user: dict = Depends(current_user)) -> Dict[str, Any]:
    return metrics.summary()


@router.get("")
def voice_status(user: dict = Depends(current_user)) -> Dict[str, Any]:
    return {"available": service.available(), "model": service.model_name(),
            "install": "" if service.available() else service.how_to_install(),
            "live": live.settings(),
            "turn": {"available": turn.available()},
            "speak": {"available": tts.available(),
                      "install": "" if tts.available() else tts.how_to_install(),
                      "engine": live.speak_engine()}}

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
        pcm = None
        if verify == "1":
            t0 = time.perf_counter()
            try:
                pcm = await asyncio.to_thread(service.decode, str(tmp))
            except Exception:
                pcm = None
            who = await asyncio.to_thread(gate.check, user["id"], str(tmp), pcm)
            check_ms = int((time.perf_counter() - t0) * 1000)
            if not gate.readable(who):
                _log.info("voice turn ignored (%s, score %s): check %d ms",
                          who.get("band"), who.get("score"), check_ms)
                return {"text": "", "language": "", "language_probability": 0.0,
                        "seconds": 0.0, "speaker": who, "ms": {"check": check_ms}}
        try:
            t1 = time.perf_counter()
            out = await asyncio.to_thread(
                service.transcribe, str(tmp), language or None,
                *(() if pcm is None else (pcm,)))
            words_ms = int((time.perf_counter() - t1) * 1000)
            out["ms"] = {"check": check_ms, "words": words_ms}
            _log.info("voice turn: check %d ms, words %d ms", check_ms, words_ms)
            metrics.record(words_ms=words_ms, check_ms=check_ms,
                           seconds=out.get("seconds", 0.0),
                           device=out.get("device", ""), model=out.get("model", ""),
                           heard=bool(out.get("text")))
            if who is not None:
                out["speaker"] = who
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
            metrics.record_error(hint)
            raise HTTPException(503, hint) from e
    finally:
        tmp.unlink(missing_ok=True)

def transcribe_unavailable() -> Dict[str, Any]:
    raise HTTPException(501, NO_MULTIPART)

router.post("")(transcribe if MULTIPART else transcribe_unavailable)

async def turn_check(clip: UploadFile = File(...),
                     user: dict = Depends(current_user)) -> Dict[str, Any]:
    """Is the sentence finished? Fast (about 50 ms), separate from whisper so
    the browser can decide how long to wait while whisper is still working."""
    if not turn.available():
        return {}
    suffix = Path(clip.filename or "clip.wav").suffix or ".wav"
    tmp = Path(tempfile.gettempdir()) / f"af-turn-{os.urandom(6).hex()}{suffix}"
    try:
        tmp.write_bytes(await clip.read())
        t0 = time.perf_counter()
        audio = await asyncio.to_thread(service.decode, str(tmp))
        p = await asyncio.to_thread(turn.probability, audio)
        out = turn.verdict(p)
        if out:
            out["ms"] = int((time.perf_counter() - t0) * 1000)
            _log.info("turn check: p=%.2f (%s) in %d ms", out["p"], out["state"], out["ms"])
        return out
    except Exception as e:
        _log.warning("turn check failed: %s", str(e)[:200])
        return {}
    finally:
        tmp.unlink(missing_ok=True)

router.post("/turn")(turn_check if MULTIPART else transcribe_unavailable)

class SpeakIn(BaseModel):
    text: str
    language: str = ""
    rate: float = 1.0

@router.post("/speak")
async def speak(body: SpeakIn,
                user: dict = Depends(current_user)) -> Response:
    if not tts.available():
        raise HTTPException(501, tts.how_to_install())
    text = body.text.strip()
    if not text:
        raise HTTPException(400, "there is nothing to say")
    if len(text) > 2000:
        raise HTTPException(400, "that reply is too long to speak in one go")
    try:
        wav = await asyncio.to_thread(
            tts.synthesize, text, body.language or None, body.rate)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    except Exception as e:
        raise HTTPException(503, str(e)[:300]) from e
    return Response(content=wav, media_type="audio/wav")
