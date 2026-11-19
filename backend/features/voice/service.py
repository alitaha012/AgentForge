from __future__ import annotations

import os
import threading
from typing import Any, Dict, Optional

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


def how_to_install() -> str:
    return ("Voice input needs the faster-whisper package. Install it with: "
            "pip install --default-timeout=120 --retries 10 -r "
            "requirements-voice.txt  — the long timeout matters, because the "
            "download is large and pip's default gives up partway on a slow "
            "link. The first recording then fetches a small model once, "
            "about 75MB, and everything after that is local.")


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
    if seconds < 0.3:
        return {"text": "", "language": "", "seconds": seconds,
                "model": model_name()}

    model = _load()
    segments, info = model.transcribe(
        audio,
        language=language or None,
        vad_filter=True,
        beam_size=1,
    )
    text = " ".join(s.text.strip() for s in segments).strip()
    if text.lower().strip(" .") in {e.strip(" .") for e in _EMPTY}:
        text = ""
    return {
        "text": text,
        "language": getattr(info, "language", "") or "",
        "seconds": seconds,
        "model": _MODEL_NAME,
    }
