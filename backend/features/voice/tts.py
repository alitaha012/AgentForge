"""Text to speech with Piper: finding voices, loading them and producing audio."""
from __future__ import annotations

import io
import logging
import os
import sys
import threading
import wave
from collections import OrderedDict
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

_log = logging.getLogger("agentforge.voice")

_VOICES: Dict[str, Any] = {}
_LOCK = threading.Lock()
_RUN = threading.Lock()

_CACHE: "OrderedDict[tuple, bytes]" = OrderedDict()
_CACHE_MAX = 64
_CACHE_MAX_CHARS = 120

DEFAULT_VOICE = {
    "en": "en_US-lessac-medium",
    "ar": "ar_JO-kareem-medium",
}


def available() -> bool:
    import importlib.util
    return importlib.util.find_spec("piper") is not None


def _requirements() -> str:
    from ...config import PROJECT_ROOT
    for rel in ("requirements/voice.txt", "requirements-voice.txt"):
        if (PROJECT_ROOT / rel).is_file():
            return rel
    return "requirements/voice.txt"


def how_to_install() -> str:
    return (f'Spoken replies need the piper-tts package. Install it with: '
            f'"{sys.executable}" -m pip install --default-timeout=120 '
            f'--retries 10 -r {_requirements()}  — use that exact python, '
            f'or it installs somewhere this server cannot see it, and keep '
            f'the long timeout, because the download is large and pip gives '
            f'up partway on a slow link. Restart the server afterwards. The '
            f'first sentence spoken in each language then fetches that '
            f'voice once, about 20–60MB, and everything after that is '
            f'local.')


def voices_dir() -> Path:
    from ...config import PROJECT_ROOT
    v = os.getenv("AGENTFORGE_TTS_VOICES_DIR", "").strip()
    return Path(v) if v else PROJECT_ROOT / "voices"


def _lang_base(tag: Optional[str]) -> str:
    base = (tag or "").strip().replace("_", "-").split("-")[0].lower()
    return base or "en"


def voice_name(lang: Optional[str]) -> str:
    base = _lang_base(lang)
    env = os.getenv(f"AGENTFORGE_TTS_VOICE_{base.upper()}", "").strip()
    if env:
        return env
    return DEFAULT_VOICE.get(base, DEFAULT_VOICE["en"])


def language_for(text: str, hint: Optional[str] = None) -> str:
    """The language to speak `text` in: its own script wins over the hint.

    The hint is the language last heard from the user, which is often not
    the language of the reply (Arabic question, English answer, or the
    reverse); an English voice reading Arabic letters is just noise.
    """
    ar = sum(1 for c in text if "\u0600" <= c <= "\u06ff" or "\u0750" <= c <= "\u077f")
    lat = sum(1 for c in text if c.isascii() and c.isalpha())
    if ar > lat:
        return "ar"
    if lat > ar and _lang_base(hint) == "ar":
        return "en"
    return hint or default_language()


def default_language() -> str:
    return os.getenv("AGENTFORGE_VOICE_LANG", "").strip() or "en"


def _paths(name: str) -> Tuple[Path, Path]:
    d = voices_dir()
    return d / f"{name}.onnx", d / f"{name}.onnx.json"


def _ensure_downloaded(name: str) -> None:
    model, config = _paths(name)
    if model.is_file() and config.is_file():
        return
    from piper.download_voices import download_voice
    model.parent.mkdir(parents=True, exist_ok=True)
    try:
        download_voice(name, model.parent)
    except Exception as e:
        low = str(e).lower()
        if "connect" in low or "urlopen" in low or "resolve" in low:
            raise RuntimeError(
                f"the {name} voice could not be downloaded. Fetching a "
                f"voice for the first time needs internet once; after "
                f"that it is local.") from e
        raise


def _load(name: str):
    with _LOCK:
        voice = _VOICES.get(name)
        if voice is not None:
            return voice
        _ensure_downloaded(name)
        from piper import PiperVoice
        model, config = _paths(name)
        voice = PiperVoice.load(str(model), config_path=str(config))
        _VOICES[name] = voice
        return voice


def warm() -> None:
    if not available():
        return
    for name in sorted({voice_name("en"), voice_name("ar")}):
        try:
            _load(name)
            _log.info("tts voice %s is loaded", name)
        except Exception as e:
            _log.warning("tts voice %s did not preload: %s", name, str(e)[:200])


def warm_in_background() -> None:
    if os.getenv("AGENTFORGE_TTS_PRELOAD", "1") != "1" or not available():
        return
    threading.Thread(target=warm, name="tts-warm", daemon=True).start()


def synthesize(text: str, language: Optional[str] = None,
               rate: float = 1.0) -> bytes:
    """Return a WAV clip of `text` spoken in the voice for `language`.

    `rate` is a plain speed multiplier (1.0 normal, 2.0 twice as fast),
    clamped to a sane range and converted to Piper's own inverse
    "length_scale" convention internally.
    """
    text = (text or "").strip()
    if not text:
        raise ValueError("there is nothing to say")

    name = voice_name(language_for(text, language))
    try:
        rate = float(rate)
    except (TypeError, ValueError):
        rate = 1.0
    if not (0.5 <= rate <= 2.0):
        rate = 1.0

    # Short lines repeat all day ("Working on it", "Agent X finished"):
    # keep the last few instead of synthesising them again.
    key = (name, round(rate, 2), text) if len(text) <= _CACHE_MAX_CHARS else None
    if key is not None:
        with _LOCK:
            hit = _CACHE.get(key)
            if hit is not None:
                _CACHE.move_to_end(key)
                return hit

    voice = _load(name)
    from piper.config import SynthesisConfig
    syn_config = SynthesisConfig(length_scale=1.0 / rate)

    buf = io.BytesIO()
    with _RUN:
        with wave.open(buf, "wb") as wav_file:
            voice.synthesize_wav(text, wav_file, syn_config=syn_config)
    data = buf.getvalue()
    if key is not None:
        with _LOCK:
            _CACHE[key] = data
            while len(_CACHE) > _CACHE_MAX:
                _CACHE.popitem(last=False)
    return data
