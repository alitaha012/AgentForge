from __future__ import annotations

import os
import re
from typing import Any, Dict, List


def _ms(name: str, default: int) -> int:
    try:
        v = int(os.getenv(name, "").strip() or default)
    except ValueError:
        return default
    return v if 0 < v <= 60000 else default


def settings() -> Dict[str, Any]:
    return {
        "speech_ms": _ms("AGENTFORGE_VOICE_SPEECH_MS", 120),
        "silence_ms": _ms("AGENTFORGE_VOICE_SILENCE_MS", 700),
        "min_utterance_ms": _ms("AGENTFORGE_VOICE_MIN_MS", 350),
        "max_utterance_ms": _ms("AGENTFORGE_VOICE_MAX_MS", 30000),
        "barge_ms": _ms("AGENTFORGE_VOICE_BARGE_MS", 320),
        "noise_floor": float(os.getenv("AGENTFORGE_VOICE_FLOOR", "") or 0.014),
        "max_spoken_chars": _ms("AGENTFORGE_VOICE_MAX_SPOKEN", 1200),
    }


_SPOKEN = {"parallel", "agent_result", "error", "unverified", "produced",
           "files_produced", "final", "blocked", "renamed", "resumed"}

_SLUG = re.compile(r"[_\-]+")


def spoken_name(name: str) -> str:
    return _SLUG.sub(" ", (name or "").strip()).strip()


def _first_sentence(text: str, limit: int = 160) -> str:
    text = " ".join((text or "").split())
    if not text:
        return ""
    m = re.search(r"(?<=[.!?])\s", text[:limit + 40])
    cut = text[:m.start() + 1] if m and m.start() < limit else text[:limit]
    return cut.strip()


def narrate(ev: Dict[str, Any]) -> str:
    kind = (ev or {}).get("kind", "")
    if kind not in _SPOKEN:
        return ""
    agent = spoken_name(ev.get("agent", ""))
    text = ev.get("text", "") or ""
    files = ev.get("files") or []

    if kind == "final":
        return text.strip()
    if kind == "parallel":
        n = re.match(r"\s*(\d+)", text)
        return (f"{n.group(1)} agents are working at once." if n
                else "Several agents are working at once.")
    if kind == "agent_result":
        opening = _first_sentence(text)
        return f"{agent} finished. {opening}" if opening else f"{agent} finished."
    if kind == "produced":
        return _said_files(agent + " wrote", files or _names(text))
    if kind == "files_produced":
        return _said_files("Ready", files or _names(text))
    if kind == "renamed":
        return ""
    if kind in ("error", "blocked", "unverified"):
        opening = _first_sentence(text, 200)
        who = f"{agent}: " if agent else ""
        return f"{who}{opening}" if opening else f"{who}something went wrong."
    if kind == "resumed":
        return "Picking up where the last run stopped."
    return ""


def _names(text: str) -> List[str]:
    return [p.strip() for p in (text or "").split(",") if p.strip()]


def _said_files(lead: str, files: List[str]) -> str:
    files = [f for f in files if f]
    if not files:
        return ""
    if len(files) == 1:
        return f"{lead} {files[0]}."
    if len(files) == 2:
        return f"{lead} {files[0]} and {files[1]}."
    return f"{lead} {len(files)} files."


def narrate_all(events: List[Dict[str, Any]]) -> List[str]:
    out: List[str] = []
    for ev in events or []:
        line = narrate(ev)
        if line and line not in out[-2:]:
            out.append(line)
    return out
