"""Voice for an AgentForge team, through LiveKit.

Run it next to a LiveKit server:

    pip install -r requirements/livekit.txt
    python scripts/livekit_worker.py dev

It waits for rooms named agentforge-<team id>-<suffix> (make one with
`agentforge livekit token TEAM`), joins, listens, sends what was said to the
team through its ask endpoint, and speaks the answer. One worker serves one
team; set it up with these variables (a .env in the project root also works):

    AGENTFORGE_URL        where AgentForge runs        (default http://localhost:8000)
    AGENTFORGE_TEAM_ID    the team to talk to
    AGENTFORGE_TOKEN      that team's webhook token (Team settings > Triggers)
    LIVEKIT_URL, LIVEKIT_API_KEY, LIVEKIT_API_SECRET   your LiveKit server
    LIVEKIT_STT           openai (default) or deepgram
    LIVEKIT_TTS           openai (default) or elevenlabs
    LIVEKIT_LANGUAGE      speech language code, default en (ar for Arabic)
    LIVEKIT_VOICE         voice name/id for the chosen TTS (optional)
    LIVEKIT_GREETING      what it says when someone joins (optional)

The helpers above `main()` need only the standard library, so they can be
tested without LiveKit installed.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import sys
import urllib.error
import urllib.request
from typing import Any, Dict, Optional

ROOM_PREFIX = "agentforge-"
OWNER_PREFIX = "user-"
SPEAK_LIMIT = 700
FILLER = "One moment, the team is working on it. "
GREETING = "Hi, I'm connected to your team. What should it do?"


class AskError(Exception):
    """Anything that stopped a question reaching the team; safe to say aloud."""


def speakable(text: str, limit: int = SPEAK_LIMIT) -> str:
    """Turn a written answer into something worth hearing: no markdown marks,
    no link addresses, and short. A long answer is cut at a sentence end and
    the listener is pointed at the dashboard for the rest."""
    t = text or ""
    t = re.sub(r"```.*?```", " ", t, flags=re.S)
    t = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", t)
    t = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", t)
    t = re.sub(r"https?://\S+", " ", t)
    t = re.sub(r"(?m)^\s{0,3}(#{1,6}|[-*+]|\d+[.)])\s+", "", t)
    t = re.sub(r"[*_`|>#~]+", "", t)
    t = re.sub(r"\s+", " ", t).strip()
    if not t:
        return "The team finished but had nothing to say."
    if len(t) <= limit:
        return t
    cut = t[:limit]
    end = max(cut.rfind(". "), cut.rfind("? "), cut.rfind("! "), cut.rfind(".؀"))
    cut = cut[:end + 1] if end > limit // 3 else cut.rsplit(" ", 1)[0]
    return cut.strip() + " The full answer is in the dashboard."


def team_of_room(room: str) -> str:
    """Team id in a room name made by AgentForge, "" for any other room."""
    if not room.startswith(ROOM_PREFIX):
        return ""
    body = room[len(ROOM_PREFIX):]
    return body.rsplit("-", 1)[0] if "-" in body else ""


def pick_owner(identities) -> str:
    """The participant the worker listens to: the first signed-in person, the
    one whose join token AgentForge made ("user-..."). Anyone else in the room,
    and any other microphone, is ignored. LiveKit gives every person a separate
    track with a logged-in identity, so this is the owner-only rule for rooms
    (the voiceprint check is for the browser's single shared microphone)."""
    for name in identities:
        if str(name).startswith(OWNER_PREFIX):
            return str(name)
    return ""


async def wait_for_owner(room: Any, timeout: float = 120.0) -> str:
    """The owner already in the room, or the first one to join, else "" after
    the timeout."""
    found = pick_owner(p.identity for p in room.remote_participants.values())
    if found:
        return found
    fut = asyncio.get_running_loop().create_future()

    def joined(participant: Any) -> None:
        name = pick_owner([participant.identity])
        if name and not fut.done():
            fut.set_result(name)

    room.on("participant_connected", joined)
    try:
        return await asyncio.wait_for(fut, timeout)
    except asyncio.TimeoutError:
        return ""
    finally:
        room.off("participant_connected", joined)


def ask_team(base_url: str, team_id: str, token: str, message: str,
             wait: int = 55) -> Dict[str, Any]:
    """Ask the team and wait for its answer (blocking)."""
    req = urllib.request.Request(
        f"{base_url.rstrip('/')}/api/teams/{team_id}/webhook/ask",
        data=json.dumps({"message": message, "wait": wait}).encode(),
        headers={"Content-Type": "application/json",
                 "Authorization": f"Bearer {token}"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=wait + 15) as r:
            return json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise AskError("The team's address or token is wrong.")
        if e.code == 409:
            raise AskError("That team is switched off.")
        if e.code == 429:
            raise AskError("Too many attempts, try again in a minute.")
        raise AskError(f"The team answered with an error ({e.code}).")
    except Exception:
        raise AskError("I could not reach AgentForge.")


def last_user_text(chat_ctx: Any) -> str:
    """What the person said last, from a LiveKit chat context."""
    for item in reversed(getattr(chat_ctx, "items", [])):
        if getattr(item, "type", "") == "message" and getattr(item, "role", "") == "user":
            return (getattr(item, "text_content", "") or "").strip()
    return ""


def answer_for_speech(res: Dict[str, Any]) -> str:
    if not res.get("finished"):
        return "The team is still working on it. Check the dashboard for the result."
    if res.get("status") != "done":
        return "The team could not finish that. Check the dashboard for why."
    return speakable(res.get("answer") or "")


def load_config(env: Optional[Dict[str, str]] = None) -> Dict[str, str]:
    e = os.environ if env is None else env
    cfg = {"url": e.get("AGENTFORGE_URL", "http://localhost:8000"),
           "team": e.get("AGENTFORGE_TEAM_ID", ""),
           "token": e.get("AGENTFORGE_TOKEN", ""),
           "stt": e.get("LIVEKIT_STT", "openai").lower(),
           "tts": e.get("LIVEKIT_TTS", "openai").lower(),
           "language": e.get("LIVEKIT_LANGUAGE", "en"),
           "voice": e.get("LIVEKIT_VOICE", ""),
           "greeting": e.get("LIVEKIT_GREETING", GREETING)}
    missing = [k for k, name in (("team", "AGENTFORGE_TEAM_ID"), ("token", "AGENTFORGE_TOKEN"))
               if not cfg[k]]
    if missing:
        raise SystemExit("Set " + " and ".join(
            n for k, n in (("team", "AGENTFORGE_TEAM_ID"), ("token", "AGENTFORGE_TOKEN"))
            if k in missing) + " first.")
    if cfg["stt"] not in ("openai", "deepgram") or cfg["tts"] not in ("openai", "elevenlabs"):
        raise SystemExit("LIVEKIT_STT must be openai or deepgram; LIVEKIT_TTS openai or elevenlabs.")
    return cfg


def build_stt(cfg: Dict[str, str]):
    if cfg["stt"] == "deepgram":
        from livekit.plugins import deepgram
        return deepgram.STT(language=cfg["language"])
    from livekit.plugins import openai
    return openai.STT(language=cfg["language"].split("-")[0])


def build_tts(cfg: Dict[str, str]):
    if cfg["tts"] == "elevenlabs":
        from livekit.plugins import elevenlabs
        kw = {"voice_id": cfg["voice"]} if cfg["voice"] else {}
        return elevenlabs.TTS(**kw)
    from livekit.plugins import openai
    kw = {"voice": cfg["voice"]} if cfg["voice"] else {}
    return openai.TTS(**kw)


def main() -> None:
    try:
        from dotenv import load_dotenv
        from pathlib import Path
        load_dotenv(Path(__file__).resolve().parent.parent / ".env")
    except Exception:
        pass
    from livekit.agents import Agent, AgentSession, JobContext, WorkerOptions, cli
    from livekit.plugins import silero

    cfg = load_config()

    class TeamAgent(Agent):
        """Has no model of its own: what the person says goes to the team,
        and the team's answer is what gets spoken."""

        def __init__(self) -> None:
            super().__init__(instructions="Pass what the person says to the team.")

        async def llm_node(self, chat_ctx, tools, model_settings):
            said = last_user_text(chat_ctx)
            if not said:
                return
            yield FILLER
            try:
                res = await asyncio.to_thread(ask_team, cfg["url"], cfg["team"],
                                              cfg["token"], said)
                yield answer_for_speech(res)
            except AskError as e:
                yield f"Sorry. {e}"

    def prewarm(proc) -> None:
        proc.userdata["vad"] = silero.VAD.load()

    async def entrypoint(ctx: JobContext) -> None:
        asked = team_of_room(ctx.room.name)
        if not asked or asked != cfg["team"]:
            # Not a room made for the team this worker serves.
            return
        await ctx.connect()
        owner = await wait_for_owner(ctx.room)
        if not owner:
            return
        session = AgentSession(stt=build_stt(cfg), tts=build_tts(cfg),
                               vad=ctx.proc.userdata["vad"])
        # Listen to the owner's track only; other participants are not heard.
        try:
            from livekit.agents import RoomInputOptions
            opts = RoomInputOptions(participant_identity=owner)
            await session.start(room=ctx.room, agent=TeamAgent(),
                                room_input_options=opts)
        except (ImportError, TypeError):
            print("warning: this livekit-agents version cannot be told whose "
                  "audio to hear; it will answer anyone in the room. Update "
                  "livekit-agents (pip install -r requirements/livekit.txt).",
                  file=sys.stderr)
            await session.start(room=ctx.room, agent=TeamAgent())
        await session.say(cfg["greeting"])

    cli.run_app(WorkerOptions(entrypoint_fnc=entrypoint, prewarm_fnc=prewarm))


if __name__ == "__main__":
    main()
