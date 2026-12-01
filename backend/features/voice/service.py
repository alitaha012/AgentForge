"""Speech to text with whisper: loading the model, decoding audio and transcribing."""
from __future__ import annotations

import logging
import os
import sys
import threading
from typing import Any, Dict, Optional

_log = logging.getLogger("agentforge.voice")

_MODEL = None
_MODEL_NAME = ""
_LOCK = threading.Lock()

_EMPTY = {
    "", ".", "you", "thank you", "thanks for watching", "thank you.",
    "thanks for watching.", "bye", "bye.", "subscribe", "music",
    "[blank_audio]", "[silence]", "[music]",
}


def available() -> bool:
    import importlib.util
    return importlib.util.find_spec("faster_whisper") is not None


def _requirements() -> str:
    from ...config import PROJECT_ROOT
    for rel in ("requirements/voice.txt", "requirements-voice.txt"):
        if (PROJECT_ROOT / rel).is_file():
            return rel
    return "requirements/voice.txt"


def how_to_install() -> str:
    return (f'Voice input needs the faster-whisper package. Install it with: '
            f'"{sys.executable}" -m pip install --default-timeout=120 '
            f'--retries 10 -r {_requirements()}  \u2014 use that exact python, or it '
            f'installs somewhere this server cannot see it, and keep the long '
            f'timeout, because the download is large and pip gives up partway '
            f'on a slow link. Restart the server afterwards. The first '
            f'recording then fetches a small model once, about 75MB, and '
            f'everything after that is local.')


def model_name() -> str:
    return os.getenv("AGENTFORGE_WHISPER_MODEL", "tiny").strip() or "tiny"


def _load():
    global _MODEL, _MODEL_NAME
    want = model_name()
    with _LOCK:
        if _MODEL is not None and _MODEL_NAME == want:
            return _MODEL
        from faster_whisper import WhisperModel
        _MODEL = WhisperModel(want, device="cpu", compute_type="int8")
        _MODEL_NAME = want
        return _MODEL


def decode(path: str, rate: int = 16000):
    import av
    import numpy as np

    with av.open(path) as container:
        if not container.streams.audio:
            raise ValueError("that recording has no audio track")
        stream = container.streams.audio[0]
        resampler = av.audio.resampler.AudioResampler(
            format="s16", layout="mono", rate=rate)
        chunks = []
        for frame in container.decode(stream):
            for out in resampler.resample(frame):
                chunks.append(out.to_ndarray().reshape(-1))
        for out in resampler.resample(None):
            chunks.append(out.to_ndarray().reshape(-1))

    if not chunks:
        return np.zeros(0, dtype=np.float32)
    pcm = np.concatenate(chunks).astype(np.float32) / 32768.0
    return pcm


def transcribe(path: str, language: Optional[str] = None) -> Dict[str, Any]:
    audio = decode(path)
    seconds = round(len(audio) / 16000.0, 1)
    peak = float(abs(audio).max()) if len(audio) else 0.0
    if seconds < 0.3:
        _log.info("clip %.1fs peak %.3f -> too short to transcribe",
                  seconds, peak)
        return {"text": "", "language": "", "seconds": seconds,
                "model": model_name(), "peak": round(peak, 3)}

    model = _load()
    segments, info = model.transcribe(
        audio,
        language=language or None,
        vad_filter=True,
        beam_size=1,
    )
    text = " ".join(s.text.strip() for s in segments).strip()
    heard = text
    if text.lower().strip(" .") in {e.strip(" .") for e in _EMPTY}:
        text = ""
    lang = getattr(info, "language", "") or ""
    if text:
        _log.info("clip %.1fs peak %.3f lang %s -> %d chars",
                  seconds, peak, lang, len(text))
    else:
        _log.info("clip %.1fs peak %.3f lang %s -> nothing (%s)",
                  seconds, peak, lang,
                  f"discarded {heard!r} as a silence hallucination" if heard
                  else "whisper returned no words")
    return {
        "text": text,
        "language": lang,
        "seconds": seconds,
        "model": _MODEL_NAME,
        "peak": round(peak, 3),
    }
