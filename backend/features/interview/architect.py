"""The architect: talks with the user, tracks what it has learned and produces the team spec."""
from __future__ import annotations

import json
import logging
import os
import re
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from ...runtimes import profiles
from ..tools.registry import REGISTRY
from ..teams.schema import TeamSpec, ValidationIssue, validate_spec

_log = logging.getLogger("agentforge.interview")

ASK_REASONING = os.getenv("HERMES_INTERVIEW_REASONING", "low").strip()
DESIGN_REASONING = os.getenv("HERMES_DESIGN_REASONING", "medium").strip()
VOICE_REASONING = os.getenv("HERMES_VOICE_REASONING", "low").strip()

_SPEC_BLOCK = re.compile(r"<spec>\s*(\{.*?\})\s*</spec>", re.S)
_PROGRESS_BLOCK = re.compile(r"<progress>\s*(\{.*?\})\s*</progress>", re.S)
_JSON_FENCE = re.compile(r"```(?:json)?\s*(\{.*?\})\s*```", re.S)

PROMPT_FILE = Path(__file__).with_name("architect_prompt.txt")

def system_prompt(full_catalogue: bool = True) -> str:
    """The architect's instructions; the wording lives in architect_prompt.txt."""
    text = PROMPT_FILE.read_text(encoding="utf-8")
    return text.replace("@@CATALOGUE@@", REGISTRY.hermes_catalogue_for_prompt(full_catalogue))

def _json_around(text: str, key: Optional[str] = None
                 ) -> Optional[Tuple[dict, int, int]]:
    if key is None:
        start = text.find("{")
        if start < 0:
            return None
    else:
        at = text.find(f'"{key}"')
        if at < 0:
            return None
        start = text.rfind("{", 0, at)
        if start < 0:
            return None
    depth, instr, esc = 0, False, False
    for i in range(start, len(text)):
        c = text[i]
        if esc:
            esc = False
            continue
        if c == "\\":
            esc = True
            continue
        if c == '"':
            instr = not instr
            continue
        if instr:
            continue
        if c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                try:
                    return json.loads(text[start:i + 1]), start, i + 1
                except json.JSONDecodeError:
                    return None
    return None

def _shape(d: dict) -> dict:
    filled = {k: v.strip() for k, v in (d.get("filled") or {}).items()
              if k in SLOTS and isinstance(v, str) and v.strip()}
    return {
        "filled": filled,
        "missing": [s for s in SLOTS if s not in filled],
        "ready": not [s for s in SLOTS if s not in filled],
        "reset": bool(d.get("reset")),
    }

def extract_progress(text: str) -> Optional[dict]:
    m = _PROGRESS_BLOCK.search(text)
    if m:
        try:
            return _shape(json.loads(m.group(1)))
        except json.JSONDecodeError:
            pass
    found = _json_around(text, "filled")
    return _shape(found[0]) if found and isinstance(found[0], dict) else None

VOICE_STYLE = (
    "\n\nTHIS MESSAGE WAS SPOKEN, AND YOUR REPLY WILL BE READ ALOUD\n"
    "Keep the visible reply to one or two short sentences, at most one "
    "question, in plain spoken words: no emoji, no markdown, no lists, no "
    "symbols. Answer in the language of the user's message (Arabic or English). "
    "Speech-to-text sometimes mishears: if the message is a fragment that makes "
    "no sense, say you did not catch it and ask them to repeat, in English "
    "unless it is clearly Arabic. Everything else in these instructions, "
    "including the progress block, still applies unchanged."
)

SLOTS = ("outcome", "deliverable", "steps", "sources", "trigger", "limits",
         "success")

def progress_so_far(history: List[Dict[str, str]]) -> Dict[str, str]:
    filled: Dict[str, str] = {}
    for m in history:
        if m.get("role") != "assistant":
            continue
        p = extract_progress(m.get("content", ""))
        if not p:
            continue
        for k, v in (p.get("filled") or {}).items():
            if k in SLOTS and isinstance(v, str) and v.strip():
                filled[k] = v.strip()
    return filled

def as_progress(filled: Dict[str, str]) -> dict:
    missing = [s for s in SLOTS if s not in filled]
    return {"filled": filled, "missing": missing, "ready": not missing}

def with_progress(reply: str, filled: Dict[str, str]) -> str:
    body = _PROGRESS_BLOCK.sub("", reply)
    found = _json_around(body, "filled")
    if found:
        body = body[:found[1]] + body[found[2]:]
    block = ("<progress>\n"
             + json.dumps({"filled": filled,
                           "missing": [s for s in SLOTS if s not in filled],
                           "ready": not [s for s in SLOTS if s not in filled]},
                          ensure_ascii=False)
             + "\n</progress>")
    return body.rstrip() + "\n" + block

def extract_spec(text: str) -> Optional[dict]:
    m = _SPEC_BLOCK.search(text) or _JSON_FENCE.search(text)
    if m:
        try:
            return json.loads(m.group(1))
        except json.JSONDecodeError:
            pass
    for key in ("main_agent", "team_name"):
        found = _json_around(text, key)
        if found and isinstance(found[0], dict) and found[0].get("main_agent"):
            return found[0]
    return None

_SPEC_MARKERS = ("subagent", "mainagent", "systemprompt", "toolset",
                 "handoffrule", "modeltier", "reasoning", "delegationdepth",
                 "manages", "supervisor", "worker")

_NOT_LETTERS = re.compile(r"[^a-z]+")

_AFFIRM = r"(ok(ay)?|yes|yep|yeah|sure|right|alright|great|perfect|absolutely)"
_GO = (r"(confirm(ed|s)?|build( it| the team| them)?|go ahead|looks good|"
       r"that'?s right|do it|make it|create it|proceed|go for it|ship it|"
       r"sounds good)")
_TAIL = r"[\s,.!]*(please|now|then|thanks|thank you)?[\s,.!]*$"

_SAID_GO = re.compile(
    r"^" + _AFFIRM + r"?[\s,.!]*" + _GO
    + r"(?:[\s,.!]+" + _GO + r")*" + _TAIL)

def _flatten(text: str) -> str:
    return _NOT_LETTERS.sub("", text.lower())

def looks_like_spec(text: str) -> bool:
    flat = _flatten(text)
    hits = sum(1 for m in _SPEC_MARKERS if m in flat)
    structural = ("subagent" in flat
                  or ("manages" in flat and "modeltier" in flat)
                  or ("supervisor" in flat and "modeltier" in flat))
    return (hits >= 4
            and len(text) >= 400
            and structural
            and extract_spec(text) is None)

def _spec_has_substance(raw) -> bool:
    if not isinstance(raw, dict):
        return False
    main = raw.get("main_agent")
    if not isinstance(main, dict) or not str(main.get("name") or "").strip():
        return False
    subs = raw.get("sub_agents")
    if not isinstance(subs, list) or not subs:
        return False
    return all(isinstance(a, dict) and str(a.get("name") or "").strip()
               for a in subs)

_STRAY_KEY = re.compile(
    r"^\s*\**\s*(filled|missing|ready)\s*\**\s*:.*$", re.M | re.I)

def strip_blocks(text: str) -> str:
    text = _SPEC_BLOCK.sub("", text)
    text = _PROGRESS_BLOCK.sub("", text)
    for key in ("filled", "main_agent"):
        found = _json_around(text, key)
        if found:
            text = text[:found[1]] + text[found[2]:]
    text = _JSON_FENCE.sub("", text)
    text = _STRAY_KEY.sub("", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()

strip_spec = strip_blocks

def _parse_problems(e: Exception) -> List[str]:
    errs = getattr(e, "errors", None)
    if not callable(errs):
        return [f"The team description could not be read: {str(e)[:200]}"]
    try:
        raw = errs()
    except Exception:
        return [f"The team description could not be read: {str(e)[:200]}"]

    out: List[str] = []
    for err in raw[:6]:
        loc = ".".join(str(p) for p in err.get("loc", ()))
        kind = err.get("type", "")
        if kind == "missing":
            out.append(f"{loc or 'the spec'} is missing")
        elif kind.endswith("_type"):
            got = err.get("input")
            shown = "nothing" if got in ("", None) else repr(got)[:40]
            out.append(f"{loc} has the wrong kind of value ({shown})")
        else:
            out.append(f"{loc}: {err.get('msg', 'is not valid')}")
    if len(raw) > 6:
        out.append(f"...and {len(raw) - 6} more")
    return out or [f"The team description could not be read: {str(e)[:200]}"]

_EXTRACT_PROMPT = """You extract facts from a conversation. You do not reply to \
it, ask anything, or design anything.

Decide which of these seven things the USER has told the assistant:

  outcome      what they want to be TRUE when the work is done — the state
               of the world, not the thing produced
  deliverable  the artifact or action that comes out, and its format
  steps        the distinct stages of the work
  sources      the data, files, systems or sites involved
  trigger      on demand, on a schedule, or on an event
  limits       rules, tone, budget, what must never happen
  success      how they will tell a good result from a bad one

outcome and deliverable are different and must never carry the same words.
"a monthly board pack without two days of manual work" is the outcome; "one
Word document, about four pages" is the deliverable. If you can only find
the artifact, the outcome is the reason they want it.

Answer with ONE JSON object and nothing else — no prose, no tags, no code
fence, no explanation:

{"outcome": "...", "trigger": "..."}

Include a key only when the USER has actually said it, in their own words
condensed to one short line. Omit every key they have not answered. Do not
infer, do not guess, and never invent a key that is not one of the seven.

People often label the parts themselves — "Deliverable:", "Steps:",
"Limits:", "Success:". When they do, take each label at its word and fill
that key. A labelled answer you left out is the worst mistake you can make
here: they wrote it down and watched you ignore it."""

_REFORMAT_PROMPT = """Below is a team specification written in the wrong \
format. Re-emit exactly the same specification as ONE JSON object inside \
<spec></spec> tags.

Keep every name, prompt, toolset, skill and number exactly as written. Do not
add agents, remove agents, rename anything or improve any wording. You are
reformatting, not designing.

Required keys: team_name, summary, main_agent {name, goal, system_prompt,
reasoning, max_delegation_depth, max_turns_per_run}, sub_agents [{name, role,
system_prompt, toolsets, skills, reasoning, model_tier, timeout_s, manages,
inputs, outputs}], handoff_rules [{from, to, when}], missing_credentials,
unsupported_requests.

Output the tags and the JSON, nothing else."""

class Architect:
    def __init__(self, runtime) -> None:
        self.runtime = runtime

    def extract_slots(self, history: List[Dict[str, str]],
                      owner: str = "") -> Dict[str, str]:
        parts: List[str] = []
        for m in history:
            role = m.get("role")
            if role == "user":
                parts.append("USER: " + (m.get("content") or ""))
            elif role == "assistant":
                said = strip_blocks(m.get("content") or "")[:600]
                if said:
                    parts.append("ASSISTANT: " + said)
        convo = "\n\n".join(parts)
        if len(convo) > 14000:
            convo = convo[:14000] + "\n\n[...later turns omitted]"
        if not convo.strip():
            return {}
        try:
            reply = self.runtime.chat(
                [{"role": "system", "content": _EXTRACT_PROMPT},
                 {"role": "user", "content": convo}],
                temperature=0, max_tokens=700,
                role="interview", stage="interview", reasoning="low",
                profile=(profiles.for_role(owner, "interview") or ""
                         if owner else ""),
            )
        except Exception as e:
            _log.warning("slot extraction call failed: %s", e)
            return {}
        found = _json_around(reply or "")
        if not found or not isinstance(found[0], dict):
            _log.warning("slot extraction returned no JSON; first 200 chars: %r",
                         (reply or "")[:200])
            return {}
        got = {k: v.strip() for k, v in found[0].items()
               if k in SLOTS and isinstance(v, str) and v.strip()}
        _log.info("slot extraction found %d of %d: %s",
                  len(got), len(SLOTS), ", ".join(sorted(got)) or "nothing")
        return got

    def reformat_spec(self, text: str, owner: str = "") -> Optional[dict]:
        try:
            reply = self.runtime.chat(
                [{"role": "system", "content": _REFORMAT_PROMPT},
                 {"role": "user", "content": text[:16000]}],
                temperature=0, max_tokens=3000,
                role="interview", stage="design", reasoning="low",
                profile=(profiles.for_role(owner, "interview") or ""
                         if owner else ""),
            )
        except Exception:
            return None
        return extract_spec(reply or "")

    @staticmethod
    def _designing(history: List[Dict[str, str]], user_message: str) -> bool:
        said = user_message.strip().lower()
        said_go = len(said) <= 60 and bool(_SAID_GO.match(said))
        return said_go or as_progress(progress_so_far(history))["ready"]

    def turn(self, history: List[Dict[str, str]], user_message: str,
             owner: str = "", files: Optional[List[dict]] = None,
             allowed: Optional[set] = None, force_design: bool = False,
             context: str = "", voice: bool = False
             ) -> Tuple[str, Optional[TeamSpec], List[ValidationIssue],
                        List[Dict[str, str]], Optional[dict]]:
        history = history + [{"role": "user", "content": user_message}]
        designing = force_design or self._designing(history, user_message)
        sys_text = system_prompt(full_catalogue=designing)
        if files:
            lines = "\n".join(f"- {f['name']} ({f['kind']})" for f in files)
            kinds = {f["kind"] for f in files}
            sys_text += (
                "\n\nFILES THE USER HAS ALREADY UPLOADED\n" + lines +
                "\nThese are in the team's workspace. Refer to them by the "
                "names above and do not ask where they live."
            )
            if "image" in kinds:
                sys_text += (" An agent that must look at an image needs the "
                             "'vision' toolset.")
            if "pdf" in kinds:
                sys_text += (" An agent that must read a PDF needs the 'pdf' "
                             "skill.")
        if allowed is not None:
            sys_text += ("\n\nTOOLSETS THIS ACCOUNT MAY GRANT\n"
                         + ", ".join(sorted(allowed)) +
                         "\nDo not give any agent a toolset outside this list. "
                         "If the work seems to need one, say so in words and "
                         "design the team without it.")
        if voice:
            sys_text += VOICE_STYLE
        prior = progress_so_far(history)
        still = [s for s in SLOTS if s not in prior]
        if prior:
            sys_text += (
                "\n\nSLOTS ALREADY ANSWERED IN THIS CONVERSATION\n"
                + "\n".join(f"- {k}: {v}" for k, v in prior.items())
                + "\nThese are settled. Do not ask about any of them again. "
                  "Repeat them in your progress block's \"filled\" and add "
                  "whatever this message answers."
            )
        if still and not force_design:
            sys_text += (
                "\n\nSTILL MISSING: " + ", ".join(still) + "\n"
                "You are GATHERING, not designing. Do not propose a team, do "
                "not name agents, do not list roles or toolsets, and do not "
                "ask the user to confirm anything. The interface is telling "
                f"them {len(prior)} of 7 are answered and the build button is "
                "disabled, so a roster now is an invitation to nothing. Never "
                "invent a job the user has not described.\n"
                "Within that, be a person. If they greet you, greet them "
                "back. If they ask who or what you are, answer in a sentence "
                "or two — you design teams of agents for whatever work they "
                "describe — and then ask. Never send the same sentence twice "
                "in a row; if you have already asked what they want and they "
                "have not said, ask differently, or offer an example of the "
                "kind of work a team can do. A question repeated word for "
                "word reads as a broken machine, and they will leave.")

        if context:
            sys_text += "\n\n" + context

        messages = [{"role": "system", "content": sys_text}] + history
        reply = self.runtime.chat(
            messages, temperature=0.4, max_tokens=2500,
            role="interview",
            stage=("design" if designing else "interview"),
            reasoning=(DESIGN_REASONING if designing else
                       (VOICE_REASONING if voice else ASK_REASONING)),
            profile=profiles.for_role(owner, "interview") or "" if owner else "",
        )
        history = history + [{"role": "assistant", "content": reply}]

        fresh_progress = extract_progress(reply) or {}
        if fresh_progress.get("reset"):
            prior = {}
            history = history[-2:]
        fresh = fresh_progress.get("filled") or {}
        merged = {
            **prior,
            **{k: v.strip() for k, v in fresh.items()
               if k in SLOTS and isinstance(v, str) and v.strip()},
        }
        if (not force_design
                and [k for k in SLOTS if k not in merged]
                and len(user_message.strip()) >= 80):
            merged.update(self.extract_slots(history, owner))
        progress = as_progress(merged)
        history[-1]["content"] = with_progress(reply, merged)
        raw = extract_spec(reply)
        rescued = False
        if raw is None and looks_like_spec(reply):
            raw = self.reformat_spec(reply, owner)
            if not _spec_has_substance(raw):
                raw = None
            rescued = raw is not None
        if raw is None:
            return strip_blocks(reply), None, [], history, progress

        try:
            spec = TeamSpec.model_validate(raw)
        except Exception as e:
            issues = [ValidationIssue(level="error", message=m)
                      for m in _parse_problems(e)]
            return (strip_blocks(reply) or "Let me correct that.", None, issues,
                    history, progress)

        issues = validate_spec(spec, REGISTRY)
        leftover = "" if rescued else strip_blocks(reply)
        text = leftover or f"Here is the team I propose for '{spec.team_name}'."
        return text, spec, issues, history, progress

    def repair(self, history: List[Dict[str, str]], issues: List[ValidationIssue],
               owner: str = ""
               ) -> Tuple[str, Optional[TeamSpec], List[ValidationIssue],
                          List[Dict[str, str]], Optional[dict]]:
        problems = "\n".join(f"- {i.message}" for i in issues if i.level == "error")
        note = ""
        joined = problems.lower()
        if "unknown hermes skill" in joined:
            note += ("\n\nThe ONLY skill names that exist are:\n"
                     + ", ".join(sorted(REGISTRY.skill_names()))
                     + "\nCopy one of those exactly, or leave \"skills\" empty. "
                       "Do not invent a name for something that is already a "
                       "toolset — reading files is the \"file\" toolset, "
                       "searching is \"web\", arithmetic is \"code_execution\".")
        if "unknown hermes toolset" in joined:
            note += ("\n\nThe ONLY toolset names that exist are:\n"
                     + ", ".join(sorted(REGISTRY.toolset_names())))
        text, spec, new_issues, after, progress = self.turn(
            history,
            "The spec you produced failed validation:\n" + problems + note +
            "\n\nEmit the full corrected spec inside <spec></spec>. Change only "
            "what the problems above name; keep every other value as it was. "
            "Do not ask me anything.",
            owner,
            force_design=True,
        )
        kept = [m for m in after if m is not after[-2]]
        return text, spec, new_issues, kept, progress
