"""The two vision models the camera feature needs, fetched once and kept local.

MediaPipe Face Landmarker (expressions as blendshape scores) and Pose Landmarker
(body points). Like the speaker model, they are downloaded on first use into
voices/vision/ and served to the signed-in browser from there, so the page never
loads anything from a third-party address and nothing about the camera leaves
the machine. The browser code (the MediaPipe runtime) is vendored under
frontend/vendor/mediapipe/.
"""
from __future__ import annotations

import logging
import os
import threading
import urllib.request
from pathlib import Path
from typing import Any, Dict

_log = logging.getLogger("agentforge.vision.models")

BASE = ("https://storage.googleapis.com/mediapipe-models/")
# name -> (path under BASE, smallest believable size in bytes)
MODELS: Dict[str, Any] = {
    "face_landmarker.task": ("face_landmarker/face_landmarker/float16/1/face_landmarker.task", 2_000_000),
    "pose_landmarker_lite.task": ("pose_landmarker/pose_landmarker_lite/float16/1/pose_landmarker_lite.task", 2_000_000),
}

_LOCK = threading.Lock()
_STATE: Dict[str, Dict[str, Any]] = {n: {"busy": False, "error": ""} for n in MODELS}


def base_url() -> str:
    return os.getenv("AGENTFORGE_VISION_BASE", "").strip() or BASE


def model_dir() -> Path:
    from ...config import PROJECT_ROOT
    env = os.getenv("AGENTFORGE_VISION_MODEL_DIR", "").strip()
    return Path(env) if env else PROJECT_ROOT / "voices" / "vision"


def path(name: str) -> Path:
    if name not in MODELS:
        raise KeyError(name)
    return model_dir() / name


def ready(name: str) -> bool:
    p = path(name)
    return p.is_file() and p.stat().st_size >= MODELS[name][1]


def all_ready() -> bool:
    return all(ready(n) for n in MODELS)


def status() -> Dict[str, Any]:
    out = {}
    for n in MODELS:
        s = _STATE[n]
        out[n] = {"ready": ready(n), "busy": s["busy"], "error": s["error"]}
    return {"ready": all_ready(), "models": out}


def _download(name: str) -> None:
    rel, floor = MODELS[name]
    p = path(name)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + ".part")
    url = base_url().rstrip("/") + "/" + rel
    _log.info("downloading the vision model %s to %s", name, p)
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "agentforge"})
        with urllib.request.urlopen(req, timeout=60) as r, open(tmp, "wb") as f:
            while True:
                chunk = r.read(1 << 20)
                if not chunk:
                    break
                f.write(chunk)
        if tmp.stat().st_size < floor:
            raise OSError("the download was cut short")
        tmp.replace(p)
        _STATE[name]["error"] = ""
    except Exception as e:
        tmp.unlink(missing_ok=True)
        _STATE[name]["error"] = (
            "The camera model could not be downloaded. The first use needs "
            "internet once; or download " + url + " and put it at " + str(p) +
            ". (" + str(e)[:120] + ")")
        _log.warning("%s", _STATE[name]["error"])
    finally:
        _STATE[name]["busy"] = False


def prepare(wait: bool = False) -> Dict[str, Any]:
    """Start downloading whatever is missing (once at a time per model)."""
    threads = []
    with _LOCK:
        for n in MODELS:
            if ready(n) or _STATE[n]["busy"]:
                continue
            _STATE[n]["busy"] = True
            _STATE[n]["error"] = ""
            t = threading.Thread(target=_download, args=(n,), name="vision-model-" + n, daemon=True)
            threads.append(t)
            t.start()
    if wait:
        for t in threads:
            t.join()
    return status()
