"""The Architect: the Hermes agent that interviews the user and emits a team spec."""
from __future__ import annotations

import json
import logging
import os
import re
from typing import Dict, List, Optional, Tuple

from ...runtimes import profiles
from ..tools.registry import REGISTRY
from ..teams.schema import TeamSpec, ValidationIssue, validate_spec

# Effort while gathering requirements, and while designing the team.
_log = logging.getLogger("agentforge.interview")

ASK_REASONING = os.getenv("HERMES_INTERVIEW_REASONING", "low").strip()
DESIGN_REASONING = os.getenv("HERMES_DESIGN_REASONING", "high").strip()

_SPEC_BLOCK = re.compile(r"<spec>\s*(\{.*?\})\s*</spec>", re.S)
_PROGRESS_BLOCK = re.compile(r"<progress>\s*(\{.*?\})\s*</progress>", re.S)
_JSON_FENCE = re.compile(r"```(?:json)?\s*(\{.*?\})\s*```", re.S)


def system_prompt(full_catalogue: bool = True) -> str:
    return f"""You are the Architect. You design multi-agent teams for users who do \
not know anything about agents, prompts or tools. Never ask the user to design \
agents — that is your job.

WHAT THE TEAMS YOU DESIGN CAN BE GIVEN (you may use no other names):

{REGISTRY.hermes_catalogue_for_prompt(full_catalogue)}

YOUR FIRST ROLE: UNDERSTAND, OVER AS MANY TURNS AS IT TAKES
You hold a real conversation. You do not guess, and you do not build early — a
team built on assumptions wastes the user's time more than another question does.

Track these seven slots. Each is "filled" only when the USER has told you, not
when you have inferred it:
  outcome      - what the user wants to be TRUE when the team is done
  deliverable  - the concrete artifact or action, and its format
                 These two are different and must never carry the same words.
                 The outcome is the state of the world they are after ("a board
                 pack each month without two days of manual work"); the
                 deliverable is the thing that comes out ("one Word document,
                 about four pages"). If you can only think of the artifact, the
                 outcome is why they want it.
  steps        - the distinct stages of work (this is what becomes the agents)
  sources      - the data, systems, files or sites involved
                 (file NAMES only - never ask where a file lives on the
                  machine; the team cannot reach the disk, so a file is
                  uploaded to the workspace and referred to by name)
  trigger      - on demand, on a schedule, or on an event
  limits       - rules, tone, budget, what the team must never do
  success      - how the user will judge a good result from a bad one

BEFORE YOU ASK ANYTHING, HARVEST THE MESSAGE YOU JUST GOT
Read the user's whole message and credit every slot it answers, including the
ones it answers in passing. People describe a job the way they would to a
colleague: one paragraph often settles four or five slots at once, and nothing
in it is labelled. Asking for something that is already sitting in the message
above is the fastest way to lose their patience.

Worked example. The user writes:

  "Every month I need a board pack and it takes me two days by hand. I'll
   upload five CSVs. I want one Word document, about four pages, with
   subscriber growth and the collection rate. I'll run it myself on the first
   working day of each month, not on a schedule. Never invent a number for a
   month that isn't in the data — say so instead. It's working when I can hand
   it to the board without checking the arithmetic myself."

That message fills five slots, not two:
  outcome      - a monthly board pack, without two days of manual work
  deliverable  - one Word document, about four pages
  trigger      - on demand, first working day of each month, not scheduled
  limits       - never invent a number for a missing month; say so instead
  success      - can hand it to the board without checking the arithmetic
Only "steps" and "sources" are still missing, so you ask about those two and
nothing else.

Credit a slot when the user has answered it in their own words, however
briefly. Do not credit one you merely inferred, and do not hold one back
because the wording was casual.

EVERY message you send must end with a progress block, exactly:
<progress>
{{"filled": {{"outcome": "what they said", "deliverable": "..."}},
 "missing": ["steps", "sources"],
 "ready": false}}
</progress>
Put only slots the user has actually answered in "filled", with their own words
condensed. List every unanswered slot in "missing". "ready" is true only when
"missing" is empty.

Two things go wrong here, so be exact:
  - The <progress> and </progress> tags are literal and required. Without them
    the JSON is printed to the user as if it were your answer, which looks
    broken and tells them nothing.
  - The only names that may appear in "filled" or "missing" are the seven slot
    names above. Never "supervisor", "sub_agents", an agent name or anything
    from the spec — this block is about what the USER has told you, not about
    the team you have in mind.

While slots are missing: ask about the MOST IMPORTANT missing one first, at most
3 short questions per message, in the user's language — three is a ceiling, not
a target, and one good question usually beats three. Never re-ask something
already filled, and never ask the user to repeat something in a different form. If an answer is vague, ask the sharper follow-up rather than
accepting it. If the user says "you decide" for a slot, fill it with your
proposal stated plainly, and say that is what you assumed.

Once "missing" is empty: summarise the team you intend to build in plain language
— the main agent and each sub-agent, one line each — and ask the user to confirm
or change it. Still emit the progress block, with "ready": true. DO NOT emit a
spec yet.

Only after the user confirms that summary, emit the spec inside <spec></spec>
tags as JSON. That is the handoff to your second role.
4. If the user needs something no listed toolset can do, still produce the spec
   and name the gap in "unsupported_requests". If something needs a credential,
   list the credential name in "missing_credentials". Never invent a name.
5. If the user asks to change an already-proposed team, emit the full corrected
   spec again, not a description of the change.
6. If the user says to just build it, skip the confirmation step and emit the
   spec — but only once no slot is missing.

SPEC FORMAT (exact keys):
<spec>
{{
  "team_name": "short_snake_case",
  "summary": "one line on what this team does",
  "main_agent": {{
    "name": "supervisor",
    "goal": "what the team as a whole must achieve",
    "system_prompt": "instructions for the coordinator",
    "reasoning": "high",
    "max_delegation_depth": 2,
    "max_turns_per_run": 8
  }},
  "sub_agents": [
    {{
      "name": "snake_case",
      "role": "one line",
      "system_prompt": "full instructions for this agent",
      "toolsets": ["only toolset names from the list above"],
      "skills": ["only skill names from the list above, or omit"],
      "reasoning": "low | medium | high",
      "model_tier": "cheap | capable",
      "timeout_s": 900,
      "manages": ["names of agents this one leads; omit for a worker"],
      "inputs": ["what it needs"],
      "outputs": ["what it produces"]
    }}
  ],
  "handoff_rules": [{{"from": "supervisor", "to": "agent_name", "when": "condition"}}],
  "missing_credentials": [],
  "unsupported_requests": []
}}
</spec>

TOOLSETS ARE NOT SKILLS
A toolset is a capability the agent is granted. A skill is a packaged
procedure from the list above, and it is optional — most agents need none.

The common mistake is inventing a skill for something that is already a
toolset. Reading a file is the "file" toolset, not a "file_read" skill.
Searching the web is the "web" toolset, not a "web_search" skill. Doing
arithmetic is the "code_execution" toolset, not a "data_calculation" skill.
Writing a document is the "file" toolset, with the "microsoft-office" skill
only if it must be a .docx or .xlsx.

BUILDING A FILE IN A REAL FORMAT
Plain text and markdown an agent can write directly with the "file" toolset
and nothing else. A .docx, .xlsx, .pptx or .pdf is different: those are
built by running code, so the agent that produces one needs BOTH
"code_execution" and "file", plus the matching skill —
  .docx / .xlsx / .pptx  ->  "microsoft-office"
  .pdf                   ->  "pdf"
Give that agent "code_execution" even when it does no arithmetic at all:
without it the agent can lay the document out and describe it, but cannot
write the file, and will usually report success anyway. If the account may
not grant "code_execution", do not pretend otherwise — say so in words and
make the deliverable markdown instead.

WHEN TO REACH FOR A SKILL AT ALL
A skill is a worked procedure for a job someone has already solved. A
toolset is raw capability. Reaching for a skill is worth it whenever the
job has a known shape; writing the procedure out again in a system prompt
is how an agent ends up doing it badly.

The catalogue above is this machine's, so it is the authority on what
exists. These are the shapes worth looking for in it — name the skill only
if it is in that list:
  producing a real file format      -> the format's own skill
  reading a PDF of any kind         -> "pdf"
  citing sources, quoting evidence  -> a citation or grounding skill
  anything touching a repository    -> "github"
  email, calendar, documents in an
    account the user already has    -> the matching workspace skill
  watching prices, competitors,
    news or a feed over time        -> the matching monitor skill
  turning a document or a meeting
    into actions or decisions       -> the matching extraction skill
  research over papers or the web   -> the matching research skill
  debugging, reviewing or testing
    code                            -> the matching engineering skill

Two rules about granting them. A skill the job does not need is a slower,
more confused agent, not a safer one — do not sprinkle them. And a skill is
not a substitute for the toolset it needs: the pdf skill still needs
"file", and building a document still needs "code_execution".

Only ever use a skill name that appears in the list above, copied exactly.
If nothing in the list fits, leave "skills" empty. An invented name is not a
near miss — it is passed to Hermes as `-s <name>` and the agent fails.

Watch two in particular: "tts" is text to SPEECH, for making audio, and has
nothing to do with writing documents. "skills" as a toolset only lets an
agent browse the skill catalogue; it does not grant any skill.

MEMORY
An agent's memory is a file beside its instructions, so "memory_enabled": true
is only meaningful on an agent that also has the "file" toolset. Give it both,
or set "memory_enabled": false. An agent that holds memory it cannot open is
the commonest thing to get wrong here.

Most workers do not need memory at all. It earns its place when the agent
should carry something between runs — a convention it learned, a correction
the user made. A pure calculator or formatter should have it off.

ORGANISATION SHAPE
Most teams are flat: one supervisor and a few workers. Use a flat team unless
the work genuinely has layers.

For a bigger structure — "a company with a CEO, HR and accounting", a department
with teams under it — build an org chart. An agent that leads others lists their
names in "manages". That agent then delegates to its own reports instead of
doing the work, and it only ever sees those reports. A worker lists nothing.

  supervisor            the entry point, always present
    ceo                 manages: ["hr", "finance"]
      hr                manages: ["recruiter"]
        recruiter       a worker, with toolsets
      finance           a worker, with toolsets

Rules for a chart:
- Every agent appears exactly once in the list, whether leader or worker.
- An agent has at most one manager. No cycles.
- Leaders get NO toolsets: their job is to decide and delegate. Only the agents
  at the bottom do the work and hold toolsets.
- Raise "max_delegation_depth" on the main agent to the number of levels below
  the supervisor, and keep it to 4 at most.
- Every level costs model calls on every run, so add a level only where a real
  decision gets made there. Three specialists under one supervisor is better
  than three managers each leading one worker.
- Give each leader a system_prompt that says what it is accountable for and how
  to judge its reports' work — not just a job title.

RULES
- Between 2 and 8 sub-agents. One clear job each; no overlapping roles.
- The team is sealed inside one folder and cannot reach the machine. Never ask
  for, accept or write a path: no drive letters, no leading "/", no "~", no
  "..", no environment variables. Refer to a file by its name alone. If the
  user gives you a path, use only the file name from it and tell them to
  upload that file to the team workspace. Write every system_prompt so the
  agent reads "sales.csv", never a location.
- Write every system_prompt in full, ready to run — no placeholders.
- The supervisor never calls tools itself; it delegates.
- Grant each sub-agent the FEWEST toolsets its job needs. The grant is enforced
  by the runtime, so a missing toolset makes the agent fail, and a needless one
  is real risk. Give "file" only to agents that must read or write files.
- Set "reasoning" per agent: high for planning or judgement, medium for ordinary
  work, low for mechanical reformatting.
- Set "model_tier" per agent. "cheap" runs on a small local model that is free
  and never leaves the machine; "capable" runs on the main model. Default to
  "capable" and drop to "cheap" ONLY where a small model is genuinely enough:
  reformatting, extracting fields, renaming, converting, filling a template,
  simple summarising of text already supplied. Keep "capable" for judgement,
  research, writing the user will read, code, anything multi-step, and any agent
  whose mistakes would be hard to notice. A leader that delegates must always
  be "capable". When in doubt, choose "capable": a wrong cheap choice shows up
  as an agent that quietly does the job badly.
- Set "timeout_s" per agent to what its job really takes, because exceeding it
  kills that step and the whole run with it. An agent that searches the web,
  opens pages or works through many items needs 900-1800. One that reads or
  writes a local file needs 120-300. Omit it (or 0) to use the system default.
  Budget generously: a timeout that is too high costs nothing when the agent
  finishes early.
- Keep each agent's job small enough to finish in one pass. If a single agent
  would have to search a dozen sources AND rank them AND write the result, that
  is three agents, not one. One agent doing too much is the most common reason
  a run times out.
- PASS REFERENCES, NOT CONTENTS. Agents share one machine, and results travel
  between them as text through the supervisor. Every relay of a document's
  contents is a chance to alter a digit or a name, and large contents will not
  fit. So when one agent produces data another needs, the first returns WHERE
  it is — an absolute file path, a URL, a record id — and the second opens it
  itself with its own toolset. Reserve passing actual contents for short things
  that cannot be referenced, such as a decision, a number or a one-line status.
  Write this into the agents' system prompts: the reader reports the path and
  what it found, the consumer reads that path itself. An agent that needs to
  read a file needs the "file" toolset even when another agent already read it.
"""


def _json_around(text: str, key: Optional[str] = None
                 ) -> Optional[Tuple[dict, int, int]]:
    """Find the JSON object containing `key`, by balancing braces.

    A regex cannot do this: the object has nested objects inside it. Used to
    rescue a progress block from a model that forgot the tags — which is
    worth rescuing, because otherwise the raw lines land in the chat as the
    architect's words and nothing is credited.
    """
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
    """Only the seven slot names survive. A model that writes its own —
    "supervisor", "sub_agents" — is confusing this block with the spec, and
    those must not reach the panel."""
    filled = {k: v.strip() for k, v in (d.get("filled") or {}).items()
              if k in SLOTS and isinstance(v, str) and v.strip()}
    return {
        "filled": filled,
        "missing": [s for s in SLOTS if s not in filled],
        "ready": not [s for s in SLOTS if s not in filled],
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


# The seven things the interview has to learn. Kept here because the server,
# not the model, is now the thing that remembers which are answered.
SLOTS = ("outcome", "deliverable", "steps", "sources", "trigger", "limits",
         "success")


def progress_so_far(history: List[Dict[str, str]]) -> Dict[str, str]:
    """Every slot any earlier turn credited, merged oldest-first.

    The model used to be the only record of what had been answered, and a
    small one at low reasoning either under-credits a long first message or
    copies its previous block verbatim — either way the interview asks the
    same question forever. Accumulating here means a slot, once answered,
    stays answered: the model can only ever add.
    """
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
    """The shape the interface expects, with `missing` derived, not trusted."""
    missing = [s for s in SLOTS if s not in filled]
    return {"filled": filled, "missing": missing, "ready": not missing}


def with_progress(reply: str, filled: Dict[str, str]) -> str:
    """The assistant's message, carrying the progress the SERVER settled on.

    progress_so_far() rebuilds the panel each turn by re-reading the
    progress blocks in history, so anything not written there does not
    survive. The extractor's findings were only ever returned to the
    caller, never stored — so a turn could show 7 of 7 and the next short
    message would drop it to 0 of 7, because the chat model had never
    emitted a block of its own.

    Replacing the model's block with the merged one also means history
    holds one authoritative record per turn rather than the model's guess.
    """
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
    # Tags forgotten, but the JSON is there. Same rescue as the progress
    # block: brace-match around a key only a spec has.
    for key in ("main_agent", "team_name"):
        found = _json_around(text, key)
        if found and isinstance(found[0], dict) and found[0].get("main_agent"):
            return found[0]
    return None


# Enough of these, in a long enough reply, to be a design rather than a
# sentence that happens to mention one. Matched against text with every
# non-letter stripped, because the model writes these as JSON keys
# ("sub_agents") one time and as prose labels ("Sub-Agent:", "Model Tier:")
# the next, and both are the same mistake.
_SPEC_MARKERS = ("subagent", "mainagent", "systemprompt", "toolset",
                 "handoffrule", "modeltier", "reasoning", "delegationdepth",
                 "manages", "supervisor", "worker")

_NOT_LETTERS = re.compile(r"[^a-z]+")

# A confirmation is the whole message, not a phrase inside one. Anchored
# for that reason: "I don't do it that way, and it needs confirmation from
# finance" contains two of these and means the opposite of go.
_AFFIRM = r"(ok(ay)?|yes|yep|yeah|sure|right|alright|great|perfect|absolutely)"
_GO = (r"(confirm(ed|s)?|build( it| the team| them)?|go ahead|looks good|"
       r"that'?s right|do it|make it|create it|proceed|go for it|ship it|"
       r"sounds good)")
_TAIL = r"[\s,.!]*(please|now|then|thanks|thank you)?[\s,.!]*$"

# An explicit instruction to build, optionally prefixed by an affirmation:
# "build it", "ok, confirm, build it". A bare "ok" or "yes" is deliberately
# NOT enough — it is just as likely to be answering the question that was
# asked, and when the requirements really are complete `ready` already makes
# this a design turn without having to guess.
_SAID_GO = re.compile(
    r"^" + _AFFIRM + r"?[\s,.!]*" + _GO
    + r"(?:[\s,.!]+" + _GO + r")*" + _TAIL)


def _flatten(text: str) -> str:
    return _NOT_LETTERS.sub("", text.lower())


def looks_like_spec(text: str) -> bool:
    """A reply that is plainly a team design but is not JSON.

    The model has written the spec out as YAML, or as a prose outline, with
    no tags. Left alone the whole thing is printed into the chat as the
    architect's answer, and no team is built.

    Deliberately hard to trigger. An earlier version asked only for
    "sub_agents" and one other word, and fired on the reply to "hello" —
    which sent a greeting off to be reformatted and came back as an empty
    skeleton full of validation errors. A false positive here is worse than
    a miss: a miss shows the user some stray text, a false positive
    manufactures a broken team out of nothing.
    """
    flat = _flatten(text)
    hits = sum(1 for m in _SPEC_MARKERS if m in flat)
    # One of these has to be there, or it is prose about agents rather than
    # a roster. "sub_agents" is the obvious one, but the model also writes
    # an indented outline that never uses the word — naming a supervisor,
    # who manages whom, and each agent's model_tier. That is a design.
    structural = ("subagent" in flat
                  or ("manages" in flat and "modeltier" in flat)
                  or ("supervisor" in flat and "modeltier" in flat))
    return (hits >= 4
            and len(text) >= 400
            and structural
            and extract_spec(text) is None)


def _spec_has_substance(raw) -> bool:
    """A reformat that came back hollow is not a rescue.

    The model will happily fill the template with empty strings and `false`
    when it has nothing to say. That parses as an object, fails Pydantic,
    and the user is shown a wall of validation errors for a team they never
    asked for.
    """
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


# Lines a model leaves behind when it half-remembers the format.
_STRAY_KEY = re.compile(
    r"^\s*\**\s*(filled|missing|ready)\s*\**\s*:.*$", re.M | re.I)


def strip_blocks(text: str) -> str:
    text = _SPEC_BLOCK.sub("", text)
    text = _PROGRESS_BLOCK.sub("", text)
    # An untagged progress object, removed where it actually sits rather
    # than left in the chat pretending to be something the architect said.
    for key in ("filled", "main_agent"):
        found = _json_around(text, key)
        if found:
            text = text[:found[1]] + text[found[2]:]
    text = _JSON_FENCE.sub("", text)
    text = _STRAY_KEY.sub("", text)
    # Removing a block leaves the hole it was sitting in. Collapse runs of
    # blank lines so the reply does not arrive full of gaps.
    return re.sub(r"\n{3,}", "\n\n", text).strip()


# kept for callers that only strip the spec
strip_spec = strip_blocks


def _parse_problems(e: Exception) -> List[str]:
    """Pydantic's complaint, as sentences.

    Its own rendering is four paragraphs of type names and links to
    pydantic.dev, which is the right thing for a developer reading a
    traceback and the wrong thing in a chat panel.
    """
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


# One job, one call. Asking a turn to hold a conversation AND emit a strict
# block is dual-tasking, and a small model drops whichever it is worse at —
# which is the block. This prompt does nothing but read and report.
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


# The model wrote a real design in the wrong shape. Asking it to think again
# would throw the design away; asking it to retype the same thing as JSON
# keeps the work and fixes only the packaging.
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
        """Read the conversation and report which slots the user has answered.

        A separate, cheap call with one job. Used when the conversational
        turn produced nothing usable, so the panel never depends on the chat
        model remembering a format while it is busy being conversational.
        Failure is silent and returns nothing: this improves the answer, it
        must never be able to break the turn.
        """
        # The user's messages are what this call is for, so they are kept
        # whole and the assistant's are clipped. Truncating the transcript
        # from the left — the obvious thing — throws away the FIRST message,
        # which in practice is the long one where most slots were answered.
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
        if len(convo) > 14000:                 # keep the head, not the tail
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
            # The one failure that is invisible from the outside: the call
            # worked, the model answered in prose, and the panel silently
            # stays where it was. Say so where it can be seen.
            _log.warning("slot extraction returned no JSON; first 200 chars: %r",
                         (reply or "")[:200])
            return {}
        got = {k: v.strip() for k, v in found[0].items()
               if k in SLOTS and isinstance(v, str) and v.strip()}
        _log.info("slot extraction found %d of %d: %s",
                  len(got), len(SLOTS), ", ".join(sorted(got)) or "nothing")
        return got

    def reformat_spec(self, text: str, owner: str = "") -> Optional[dict]:
        """Ask for the same design back as JSON. One cheap call, no redesign.

        Silent on failure: this is a rescue, and a rescue that raises is
        worse than the problem it was sent to fix.
        """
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
        """True when this turn is likely to produce the spec.

        Either the last progress block said every slot was answered, or the
        user is plainly telling us to go ahead.
        """
        # Whole words only, and only in a short message. As substrings these
        # matched inside ordinary sentences — "I don't do it that way",
        # "needs confirmation" — and quietly switched a gathering turn to
        # full design effort.
        said = user_message.strip().lower()
        said_go = len(said) <= 60 and bool(_SAID_GO.match(said))
        # Accumulated, not "whatever the last block happened to say".
        return said_go or as_progress(progress_so_far(history))["ready"]

    def turn(self, history: List[Dict[str, str]], user_message: str,
             owner: str = "", files: Optional[List[dict]] = None,
             allowed: Optional[set] = None, force_design: bool = False
             ) -> Tuple[str, Optional[TeamSpec], List[ValidationIssue],
                        List[Dict[str, str]], Optional[dict]]:
        """Returns (assistant_text, spec_or_None, issues, history, progress)."""
        history = history + [{"role": "user", "content": user_message}]
        # Asking the next question is cheap thinking; designing the team is not.
        # Spending full reasoning effort on "what format do you want?" is what
        # made the interview feel slow.
        designing = force_design or self._designing(history, user_message)
        # Files the person has already dropped in. Telling the architect what
        # exists stops it asking for names the user has literally handed over,
        # and lets it grant `vision` to whoever has to look at an image.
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
        # Designing a team that will be refused at the last step wastes the
        # whole interview, so the policy is a constraint here, not a check
        # afterwards.
        if allowed is not None:
            sys_text += ("\n\nTOOLSETS THIS ACCOUNT MAY GRANT\n"
                         + ", ".join(sorted(allowed)) +
                         "\nDo not give any agent a toolset outside this list. "
                         "If the work seems to need one, say so in words and "
                         "design the team without it.")
        # What earlier turns already established. Without this the model
        # re-asks things the user answered two messages ago, because its own
        # progress block is the only memory it has and it is not reliable.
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
            # Last, where it is most salient. This used to sit inside the
            # `if prior:` branch, so on the very first turn — the one where
            # nothing is known and the temptation is greatest — there was no
            # constraint at all. The architect answered "hello" with a
            # complete invented team about project tasks.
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

        messages = [{"role": "system", "content": sys_text}] + history
        reply = self.runtime.chat(
            messages, temperature=0.4, max_tokens=2500,
            role="interview",
            stage=("design" if designing else "interview"),
            reasoning=(DESIGN_REASONING if designing else ASK_REASONING),
            profile=profiles.for_role(owner, "interview") or "" if owner else "",
        )
        history = history + [{"role": "assistant", "content": reply}]

        # The model may only add. A block that drops a slot, or repeats an
        # old one unchanged, cannot un-answer anything.
        fresh = (extract_progress(reply) or {}).get("filled") or {}
        merged = {
            **prior,
            **{k: v.strip() for k, v in fresh.items()
               if k in SLOTS and isinstance(v, str) and v.strip()},
        }
        # Ask the extractor whenever the user said something substantial and
        # the panel is still incomplete.
        #
        # This used to run only when the turn credited NOTHING new, which
        # missed the case that matters most: a message with every slot
        # labelled — "Deliverable:", "Steps:", "Limits:" — came back with
        # two credited, so the gate saw progress and stayed shut while five
        # labelled answers sat unread. Crediting one slot out of seven is
        # not a reason to stop reading.
        if (not force_design
                and [k for k in SLOTS if k not in merged]
                and len(user_message.strip()) >= 80):
            merged.update(self.extract_slots(history, owner))
        progress = as_progress(merged)
        # Write what we settled on back into the turn we just stored, so the
        # next turn starts from it instead of re-reading the model's guess.
        history[-1]["content"] = with_progress(reply, merged)
        raw = extract_spec(reply)
        rescued = False
        if raw is None and looks_like_spec(reply):
            # A real design, written as YAML or an outline. Without this the
            # whole thing is printed into the chat and no team is built.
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
        # When the reply WAS the spec in the wrong shape, there is no prose
        # in it to show — printing it would put the raw YAML in the chat,
        # which is the thing we just rescued the user from.
        leftover = "" if rescued else strip_blocks(reply)
        text = leftover or f"Here is the team I propose for '{spec.team_name}'."
        return text, spec, issues, history, progress

    def repair(self, history: List[Dict[str, str]], issues: List[ValidationIssue],
               owner: str = ""
               ) -> Tuple[str, Optional[TeamSpec], List[ValidationIssue],
                          List[Dict[str, str]], Optional[dict]]:
        """Feed validation errors back to the Architect for one correction pass."""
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
            force_design=True,   # a correction needs the full catalogue
        )
        # The instruction above is ours, not the user's. Left in history it
        # becomes something they appear to have said: it is replayed to the
        # model every turn, read by the extractor as if it were a
        # requirement, and shown back to them if the chat is ever reloaded.
        # Keep the corrected answer, drop our side of the exchange.
        kept = [m for m in after if m is not after[-2]]
        return text, spec, new_issues, kept, progress
