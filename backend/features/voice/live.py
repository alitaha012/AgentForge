from __future__ import annotations

import os
from typing import Any, Dict


def _ms(name: str, default: int) -> int:
    try:
        v = int(os.getenv(name, "").strip() or default)
    except ValueError:
        return default
    return v if 0 < v <= 60000 else default


ENGINES = ("auto", "browser", "whisper")


def engine() -> str:
    v = os.getenv("AGENTFORGE_VOICE_ENGINE", "auto").strip().lower()
    return v if v in ENGINES else "auto"


SPEAK_ENGINES = ("auto", "browser", "piper")


def speak_engine() -> str:
    v = os.getenv("AGENTFORGE_TTS_ENGINE", "auto").strip().lower()
    return v if v in SPEAK_ENGINES else "auto"


def _early_ms() -> int:
    """Silence after which whisper starts on a guess that the turn is over.

    0 turns it off. Must be shorter than the silence that confirms the turn.
    """
    try:
        v = int(os.getenv("AGENTFORGE_VOICE_EARLY_MS", "").strip() or 300)
    except ValueError:
        return 300
    return v if 0 <= v < 60000 else 300


def turn_mode() -> str:
    """What the end-of-turn model may do: off, extend (wait longer when the
    sentence sounds unfinished) or full (also answer sooner when it sounds finished)."""
    v = os.getenv("AGENTFORGE_TURN_MODE", "extend").strip().lower()
    return v if v in ("off", "extend", "full") else "extend"


def settings() -> Dict[str, Any]:
    return {
        "speech_ms": _ms("AGENTFORGE_VOICE_SPEECH_MS", 120),
        "silence_ms": _ms("AGENTFORGE_VOICE_SILENCE_MS", 700),
        "early_ms": _early_ms(),
        "turn_mode": turn_mode(),
        "fast_ms": _ms("AGENTFORGE_VOICE_FAST_MS", 400),
        "slow_ms": _ms("AGENTFORGE_VOICE_SLOW_MS", 1300),
        "min_utterance_ms": _ms("AGENTFORGE_VOICE_MIN_MS", 350),
        "max_utterance_ms": _ms("AGENTFORGE_VOICE_MAX_MS", 30000),
        "barge_ms": _ms("AGENTFORGE_VOICE_BARGE_MS", 200),
        "noise_floor": float(os.getenv("AGENTFORGE_VOICE_FLOOR", "") or 0.014),
        "max_spoken_chars": _ms("AGENTFORGE_VOICE_MAX_SPOKEN", 1200),
        "lang": os.getenv("AGENTFORGE_VOICE_LANG", "").strip(),
        "engine": engine(),
    }
