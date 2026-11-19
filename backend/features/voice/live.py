"""Turn-taking for a spoken conversation, and what is worth saying out loud.

Every guide to voice agents is written for a phone bot answering in 500ms,
and almost none of that transfers here. Two measurements decide this design.

A Hermes call costs ~15s of process start before the model is reached, and
`hermes proxy` -- the one thing that removes it -- only forwards to nous or
xai, so it cannot serve a Claude login. And nothing in this app streams
tokens: the interview is a plain JSON POST and a run's answer arrives as one
`final` event at the end. There is no token stream to overlap speech with,
and no way to make the first word arrive sooner.

So the pattern everyone writes about -- stream the model into the speaker at
clause boundaries -- has nothing to attach to. Chasing it would mean
rebuilding the runtime for a saving the transport will not give back.

What CAN be made live is everything either side of the model:

  - the person's turn, which needs no button: the browser listens, decides
    when they stopped talking, and sends. That is pure latency saved.
  - the wait, which is the actual failure. A team run is a minute of silence
    with no screen being watched. But the run already streams events the
    whole way through -- who was handed what, who finished, what was
    written. Spoken as they arrive, the wait stops being silence.
  - the interruption. Someone who already knows the answer must be able to
    talk over it.

This module owns the rules for all three, in Python rather than in the view,
because they are the part worth testing and tuning: thresholds that decide
when a turn ends are the hardest thing in voice to get right, and the browser
should be reading them, not deciding them.
"""
from __future__ import annotations

import os
import re
from typing import Any, Dict, List


def _ms(name: str, default: int) -> int:
    """A threshold, overridable without a code change.

    Turn detection is the one setting that has to be tuned against a real
    room and a real microphone: too eager and it cuts people off mid-thought,
    too patient and every exchange has a dead pause in it. Nobody gets these
    right from a desk.
    """
    try:
        v = int(os.getenv(name, "").strip() or default)
    except ValueError:
        return default
    return v if 0 < v <= 60000 else default


def settings() -> Dict[str, Any]:
    """What the browser's listener should use.

    The defaults are the ones the literature converges on -- a turn opens
    after about 100ms of speech and closes after about half a second of
    silence -- with one deliberate difference. `barge_ms` is far longer than
    `speech_ms`: starting a turn on a cough costs a wasted transcription,
    but cutting the agent off on a cough loses what it was saying. An
    interruption has to be meant, so it has to be sustained.
    """
    return {
        # opening a turn
        "speech_ms": _ms("AGENTFORGE_VOICE_SPEECH_MS", 120),
        "silence_ms": _ms("AGENTFORGE_VOICE_SILENCE_MS", 700),
        "min_utterance_ms": _ms("AGENTFORGE_VOICE_MIN_MS", 350),
        "max_utterance_ms": _ms("AGENTFORGE_VOICE_MAX_MS", 30000),
        # interrupting the agent while it is speaking
        "barge_ms": _ms("AGENTFORGE_VOICE_BARGE_MS", 320),
        # Above the room, below a voice. Echo cancellation in the browser
        # removes most of the agent's own playback from the microphone, but
        # not all of it on laptop speakers, and what gets through is quiet.
        # A floor that only speech clears is the second line of defence
        # against the agent interrupting itself.
        "noise_floor": float(os.getenv("AGENTFORGE_VOICE_FLOOR", "") or 0.014),
        # how long a reply may be before it is summarised rather than read
        "max_spoken_chars": _ms("AGENTFORGE_VOICE_MAX_SPOKEN", 1200),
    }


# ---------------------------------------------------------------- narration
#
# Which events are worth hearing. A run emits thirty or more, and reading all
# of them aloud would be worse than silence -- the useful ones are the ones
# that change what the person would do: who is working, what landed, what
# went wrong. Grants, thinking ticks and plans are for the eye; they scroll
# past and cost nothing to ignore, which is not true of a voice.

# Said aloud; everything else is seen, not heard.
_SPOKEN = {"parallel", "agent_result", "error", "unverified", "produced",
           "files_produced", "final", "blocked", "renamed", "resumed"}

_SLUG = re.compile(r"[_\-]+")


def spoken_name(name: str) -> str:
    """`returns_analyst` is read aloud as "returns analyst"."""
    return _SLUG.sub(" ", (name or "").strip()).strip()


def _first_sentence(text: str, limit: int = 160) -> str:
    """The opening of a result, for reading out."""
    text = " ".join((text or "").split())
    if not text:
        return ""
    m = re.search(r"(?<=[.!?])\s", text[:limit + 40])
    cut = text[:m.start() + 1] if m and m.start() < limit else text[:limit]
    return cut.strip()


def narrate(ev: Dict[str, Any]) -> str:
    """One short line to say aloud for a run event, or "" to stay quiet.

    Phrased as something a person would say about work in progress, not as a
    log line read out. "returns analyst finished" is a sentence; "event
    agent_result returns_analyst" is a computer talking.
    """
    kind = (ev or {}).get("kind", "")
    if kind not in _SPOKEN:
        return ""
    agent = spoken_name(ev.get("agent", ""))
    text = ev.get("text", "") or ""
    files = ev.get("files") or []

    if kind == "final":
        return text.strip()
    if kind == "parallel":
        # "3 agents working at once: a, b, c" -- the count is the news.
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
        return ""                      # housekeeping; visible, not audible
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
    """"wrote three files" beyond a couple -- a list of filenames read out
    loud is unusable, and the names are on the screen anyway."""
    files = [f for f in files if f]
    if not files:
        return ""
    if len(files) == 1:
        return f"{lead} {files[0]}."
    if len(files) == 2:
        return f"{lead} {files[0]} and {files[1]}."
    return f"{lead} {len(files)} files."


def narrate_all(events: List[Dict[str, Any]]) -> List[str]:
    """Narration for a sequence, with the repetition taken out.

    Three agents finishing together produce three near-identical lines, and
    hearing the same sentence three times is how a voice interface starts
    sounding broken.
    """
    out: List[str] = []
    for ev in events or []:
        line = narrate(ev)
        if line and line not in out[-2:]:
            out.append(line)
    return out
