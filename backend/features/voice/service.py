"""Speech to text with whisper: loading the model, decoding audio and transcribing."""
from __future__ import annotations

import logging
import os
import sys
import threading
import warnings
from typing import Any, Dict, Optional

_log = logging.getLogger("agentforge.voice")

_MODEL = None
_MODEL_NAME = ""
_LOCK = threading.Lock()
_RUN = threading.Lock()
_LAST_USED = 0.0

_EMPTY = {
    "", ".", "you", "thank you", "thanks for watching", "thank you.",
    "thanks for watching.", "bye", "bye.", "subscribe", "music",
    "[blank_audio]", "[silence]", "[music]",
}


_ARABIC_CREDITS = {
    "ترجمة نانسي قنقر", "اشتركوا في القناة", "اشترك في القناة",
    "شكرا على المشاهدة", "شكرا للمشاهدة", "لا تنسوا الاشتراك في القناة",
}


def _plain(text: str) -> str:
    import re
    return re.sub(r"[^\w\s]", "", text.lower()).strip()


def is_filler(text: str) -> bool:
    """True for what whisper makes up from silence: "thank you", subtitle credits."""
    plain = _plain(text)
    return (plain in {_plain(e) for e in _EMPTY}
            or plain in {_plain(a) for a in _ARABIC_CREDITS})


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


def whisper_language(tag: Optional[str]) -> Optional[str]:
    base = (tag or "").strip().replace("_", "-").split("-")[0].lower()
    return base or None


def default_language() -> str:
    return os.getenv("AGENTFORGE_VOICE_LANG", "").strip()


def warm() -> None:
    if not available():
        return
    try:
        _load()
        _log.info("speech model %s is loaded", model_name())
    except Exception as e:
        _log.warning("speech model did not preload: %s", str(e)[:200])


def warm_in_background() -> None:
    if os.getenv("AGENTFORGE_VOICE_PRELOAD", "1") != "1" or not available():
        return
    threading.Thread(target=warm, name="voice-warm", daemon=True).start()
    if idle_minutes() > 0:
        threading.Thread(target=_idle_watch, name="voice-idle", daemon=True).start()


def idle_minutes() -> float:
    """Minutes without speech after which the model is dropped from memory
    (frees the GPU for a local LLM). 0 keeps it loaded. Reloading turbo takes
    about 2.5 s on the test laptop, so the next clip after an idle spell is slower."""
    try:
        return max(0.0, float(os.getenv("AGENTFORGE_WHISPER_IDLE_MIN", "").strip() or 0))
    except ValueError:
        return 0.0


def unload_if_idle(now: Optional[float] = None) -> bool:
    """Drop the model when it has been idle long enough. Returns True if dropped."""
    global _MODEL, _DEVICE
    limit = idle_minutes() * 60
    if limit <= 0 or _MODEL is None:
        return False
    import time
    now = time.time() if now is None else now
    if now - _LAST_USED < limit:
        return False
    if not _RUN.acquire(blocking=False):
        return False
    try:
        with _LOCK:
            if _MODEL is None:
                return False
            _MODEL = None
            _DEVICE = ""
    finally:
        _RUN.release()
    import gc
    gc.collect()
    _log.info("speech model unloaded after %.0f idle minutes", limit / 60)
    return True


def _idle_watch() -> None:
    import time
    while True:
        time.sleep(30)
        try:
            unload_if_idle()
        except Exception:
            pass


def model_name() -> str:
    return os.getenv("AGENTFORGE_WHISPER_MODEL", "base").strip() or "base"


def model_source(name: str) -> str:
    """A model name for faster-whisper, or the folder of a model downloaded
    with scripts/fetch_model.py (given relative to the project folder)."""
    from ...config import PROJECT_ROOT
    folder = PROJECT_ROOT / name
    return str(folder) if folder.is_dir() else name


_DEVICE = ""
_FORCE_CPU = False


def _cuda_present() -> bool:
    try:
        import ctranslate2
        return ctranslate2.get_cuda_device_count() > 0
    except Exception:
        return False


def pick_runtime() -> tuple:
    """(device, compute_type) from AGENTFORGE_WHISPER_DEVICE / _COMPUTE.

    "auto" uses the GPU when ctranslate2 can see one and the CPU otherwise.
    The compute type follows the device (float16 on GPU, int8 on CPU)
    unless AGENTFORGE_WHISPER_COMPUTE names one.
    """
    want = os.getenv("AGENTFORGE_WHISPER_DEVICE", "auto").strip().lower()
    if _FORCE_CPU or want == "cpu":
        device = "cpu"
    elif want == "cuda":
        device = "cuda"
    else:
        device = "cuda" if _cuda_present() else "cpu"
    compute = os.getenv("AGENTFORGE_WHISPER_COMPUTE", "").strip().lower()
    if not compute or compute == "auto":
        compute = "float16" if device == "cuda" else "int8"
    return device, compute


def runtime() -> Dict[str, str]:
    """What the loaded model runs on, for status and logs."""
    return {"model": _MODEL_NAME or model_name(), "device": _DEVICE or "not loaded"}


def _fall_back_to_cpu(why: Exception) -> None:
    global _MODEL, _FORCE_CPU
    _log.warning("whisper on the GPU failed (%s); switching to the CPU",
                 str(why)[:200])
    with _LOCK:
        _FORCE_CPU = True
        _MODEL = None


def _add_cuda_dll_dirs() -> list:
    """Let ctranslate2 find cuBLAS/cuDNN installed from pip (Windows).

    `pip install nvidia-cublas-cu12 nvidia-cudnn-cu12` puts the DLLs under
    site-packages/nvidia/*/bin, which Windows does not search by itself.
    ctranslate2 loads them with a plain LoadLibrary at run time, and that
    follows PATH, not the directories os.add_dll_directory registers, so the
    folders go into both.
    """
    if sys.platform != "win32":
        return []
    import importlib.util
    spec = importlib.util.find_spec("nvidia")
    roots = list(spec.submodule_search_locations or []) if spec else []
    found = []
    for base in roots:
        for sub in sorted(os.listdir(base)):
            d = os.path.join(base, sub, "bin")
            if os.path.isdir(d) and any(
                    f.lower().endswith(".dll") for f in os.listdir(d)):
                found.append(d)
    have = os.environ.get("PATH", "").split(os.pathsep)
    for d in found:
        if d not in have:
            os.environ["PATH"] = d + os.pathsep + os.environ.get("PATH", "")
        if hasattr(os, "add_dll_directory"):
            try:
                os.add_dll_directory(d)
            except OSError:
                pass
    if found:
        _log.info("cuda libraries found in %s", "; ".join(found))
    else:
        _log.info("no pip-installed NVIDIA libraries found (nvidia-cublas-cu12,"
                  " nvidia-cudnn-cu12)")
    return found


def _gpu_selftest(model) -> None:
    """Run one second of silence so a broken GPU setup fails now, at load."""
    import numpy as np
    segments, _ = model.transcribe(np.zeros(16000, dtype=np.float32),
                                   language="en", beam_size=1)
    list(segments)


def _load():
    global _MODEL, _MODEL_NAME, _DEVICE, _LAST_USED
    want = model_name()
    with _LOCK:
        if _MODEL is not None and _MODEL_NAME == want:
            return _MODEL
        os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
        warnings.filterwarnings(
            "ignore", message=".*cache-system uses symlinks.*",
            category=UserWarning)
        from faster_whisper import WhisperModel
        device, compute = pick_runtime()
        try:
            if device == "cuda":
                _add_cuda_dll_dirs()
            _MODEL = WhisperModel(model_source(want), device=device,
                                  compute_type=compute)
            if device == "cuda":
                _gpu_selftest(_MODEL)
        except Exception as e:
            if device != "cuda":
                raise
            _log.warning("whisper %s could not load on the GPU (%s); "
                         "using the CPU", want, str(e)[:200])
            device, compute = "cpu", "int8"
            _MODEL = WhisperModel(model_source(want), device=device,
                                  compute_type=compute)
        _MODEL_NAME = want
        _LAST_USED = __import__("time").time()
        _DEVICE = f"{device}/{compute}"
        _log.info("whisper %s loaded on %s (%s)", want, device, compute)
        return _MODEL


def _decode_wav(path: str, rate: int):
    import wave

    import numpy as np

    with wave.open(path, "rb") as w:
        if (w.getframerate() != rate or w.getnchannels() != 1
                or w.getsampwidth() != 2):
            return None
        raw = w.readframes(w.getnframes())
    return np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0


def decode(path: str, rate: int = 16000):
    if path.lower().endswith(".wav"):
        try:
            pcm = _decode_wav(path, rate)
        except Exception:
            pcm = None
        if pcm is not None:
            return pcm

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


def _vad_pad_ms() -> int:
    """Audio kept around speech so word edges are not clipped (was 200)."""
    try:
        return max(0, int(os.getenv("AGENTFORGE_WHISPER_VAD_PAD_MS", "400")))
    except ValueError:
        return 400


def _vad_silence_ms() -> int:
    try:
        return max(100, int(os.getenv("AGENTFORGE_WHISPER_VAD_MS", "500")))
    except ValueError:
        return 500


def hotwords() -> Optional[str]:
    """Words whisper should lean towards (names it has never heard).

    AGENTFORGE_WHISPER_HOTWORDS="Dify, AgentForge, MCP". Empty means none:
    a hint can also pull silence or similar sounds toward those words, so it
    is off until the benchmark shows it helps on your own recordings.
    """
    raw = os.getenv("AGENTFORGE_WHISPER_HOTWORDS", "").strip()
    return ", ".join(w.strip() for w in raw.split(",") if w.strip()) or None


def hotwords_for(language: Optional[str]) -> Optional[str]:
    """The hint, except when the speaker is known to be speaking Arabic.

    On the recorded test clips the hint fixed mixed Arabic/English speech
    (WER 0.60 -> 0.42) but made pure Arabic worse (0.27 -> 0.33), so it is
    left out when the language is fixed to Arabic.
    """
    return None if whisper_language(language) == "ar" else hotwords()


def allowed_languages() -> list:
    """Languages auto-detection may choose from (AGENTFORGE_VOICE_LANGS).

    Whisper's free choice among ~100 languages sometimes lands on the wrong
    one for a short Arabic clip (Chinese, say), and the page then keeps that
    language for the rest of the session. Empty means no restriction.
    """
    raw = os.getenv("AGENTFORGE_VOICE_LANGS", "ar,en")
    return [x.strip().lower() for x in raw.split(",") if x.strip()]


def pick_language(model, audio, prefer: str = "") -> tuple:
    """Choose the clip's language from the allowed set.

    With a `prefer`red language (the one the person has been speaking) the
    clip must clearly sound like another allowed language to switch: a short
    English clip forced through Arabic comes out as nonsense, so a coin-flip
    detection must not flip the session.
    """
    allowed = allowed_languages()
    if not allowed:
        return None, 0.0
    try:
        _, _, probs = model.detect_language(audio)
        got = {c: float(p) for c, p in probs if c in allowed}
        # Compare the allowed languages with each other: on a short clip the
        # raw probabilities are low even for clear speech (0.25 for a clean
        # English sentence on the large-v3-turbo model).
        total = sum(got.values())
        if got and total > 0:
            got = {c: p / total for c, p in got.items()}
        if got:
            best = max(got, key=got.get)
            if prefer and prefer in got and best != prefer:
                seconds = len(audio) / 16000.0
                if got[best] < _SWITCH_P or seconds < 1.2:
                    return prefer, got[prefer]
            return best, got[best]
    except Exception as e:
        _log.warning("language detection failed (%s); letting whisper choose", e)
    return (prefer or None), 0.0


_SWITCH_P = 0.85


def _run_model(model, audio, language):
    lang = language or default_language()
    prefer = ""
    if lang.startswith("~"):          # "~en": usually English, switch only if sure
        prefer, lang = lang[1:], ""
    picked, picked_p = (None, 0.0) if lang else pick_language(model, audio, prefer)
    if picked:
        lang = picked
    segments, info = model.transcribe(
        audio,
        hotwords=hotwords_for(lang),
        language=whisper_language(lang),
        vad_filter=True,
        vad_parameters={"min_silence_duration_ms": _vad_silence_ms(),
                        "speech_pad_ms": _vad_pad_ms()},
        beam_size=int(os.getenv("AGENTFORGE_WHISPER_BEAM", "5") or 5),
        condition_on_previous_text=False,
    )
    if picked:
        from types import SimpleNamespace
        info = SimpleNamespace(language=picked, language_probability=picked_p)
    return _join(segments), info


def _join(segments) -> str:
    """Join the segments, dropping those whisper itself marks as silence.

    A segment is dropped only when both signals agree: a high chance of no
    speech AND a low average log-probability, the same rule whisper uses
    internally (defaults 0.6 and -1.0, set with AGENTFORGE_WHISPER_NO_SPEECH
    and AGENTFORGE_WHISPER_LOGPROB).
    """
    try:
        no_speech = float(os.getenv("AGENTFORGE_WHISPER_NO_SPEECH", "0.6"))
        logprob = float(os.getenv("AGENTFORGE_WHISPER_LOGPROB", "-1.0"))
    except ValueError:
        no_speech, logprob = 0.6, -1.0
    kept = []
    for seg in segments:
        silent = (getattr(seg, "no_speech_prob", 0.0) or 0.0) > no_speech
        unsure = (getattr(seg, "avg_logprob", 0.0) or 0.0) < logprob
        if silent and unsure:
            continue
        kept.append(seg.text.strip())
    return " ".join(kept).strip()


def level_up(audio, peak: float):
    """Raise a quiet clip towards a normal level before whisper hears it.

    A far or soft voice (peak 0.1-0.2) is transcribed noticeably worse than
    the same words at a normal level, so the gain is lifted, at most 8x, up
    to a peak of 0.9. Silence-level clips (under 0.01) are left alone so
    that room noise is not blown up into words.
    """
    if peak < 0.01 or peak >= 0.5:
        return audio
    return audio * min(0.9 / peak, 8.0)


def transcribe(path: str, language: Optional[str] = None,
               pcm=None) -> Dict[str, Any]:
    import time
    t0 = time.perf_counter()
    audio = pcm if pcm is not None else decode(path)
    decode_ms = int((time.perf_counter() - t0) * 1000)
    seconds = round(len(audio) / 16000.0, 1)
    peak = float(abs(audio).max()) if len(audio) else 0.0
    if seconds < 0.3:
        _log.info("clip %.1fs peak %.3f -> too short to transcribe",
                  seconds, peak)
        return {"text": "", "language": "", "language_probability": 0.0,
                "seconds": seconds, "model": model_name(), "peak": round(peak, 3)}

    global _LAST_USED
    audio = level_up(audio, peak)
    t1 = time.perf_counter()
    with _RUN:
        _LAST_USED = time.time()
        model = _load()
        try:
            text, info = _run_model(model, audio, language)
        except Exception as e:
            if not _DEVICE.startswith("cuda"):
                raise
            _fall_back_to_cpu(e)
            text, info = _run_model(_load(), audio, language)
    infer_ms = int((time.perf_counter() - t1) * 1000)
    _LAST_USED = time.time()
    heard = text
    if is_filler(text):
        text = ""
    lang = getattr(info, "language", "") or ""
    lang_prob = float(getattr(info, "language_probability", 0.0) or 0.0)
    if text:
        _log.info("clip %.1fs peak %.3f lang %s (%.2f) -> %d chars "
                  "(decode %dms, whisper %dms on %s)", seconds, peak, lang,
                  lang_prob, len(text), decode_ms, infer_ms, _DEVICE)
    else:
        _log.info("clip %.1fs peak %.3f lang %s (%.2f) -> nothing (%s)",
                  seconds, peak, lang, lang_prob,
                  f"discarded {heard!r} as a silence hallucination" if heard
                  else "whisper returned no words")
    return {
        "text": text,
        "language": lang,
        "language_probability": round(lang_prob, 3),
        "seconds": seconds,
        "model": _MODEL_NAME,
        "peak": round(peak, 3),
        "decode_ms": decode_ms,
        "infer_ms": infer_ms,
        "device": _DEVICE,
    }
