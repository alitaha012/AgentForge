"""Agent-team orchestration: create the agents from a spec, then run them.

LocalOrchestrator runs the supervisor/sub-agent loop here, calling Hermes once
per agent turn. Each sub-agent is one `hermes -z` invocation carrying its own
toolset grant, skills, reasoning level and working directory, so Hermes executes
the tools and this module only routes work and collects results.
"""
from __future__ import annotations

import json
import os
import queue
import threading
import re
import time
import urllib.request
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Protocol, Set

from ...runtimes import profiles
from ...security import trust
from . import verify
from ..teams import builder
from ..workspace import jail as workspace
from ..workspace import provenance
from . import repository as store
from ...config import int_env
from ..tools.registry import REGISTRY
from ..teams.schema import TeamSpec


def _ws_files(root: str) -> Dict[str, int]:
    """name -> size for every file at the top of the workspace."""
    try:
        return {p.name: p.stat().st_size
                for p in Path(root).iterdir()
                if p.is_file() and not workspace.is_machinery(p.name)}
    except OSError:
        return {}


def _plan_steps(reply: str) -> List[Dict[str, str]]:
    """The supervisor's checklist, as steps with a state.

    Each step may carry [done], [now] or [next]; anything unmarked is still
    to do. Parsing it here means the interface can show a plan rather than a
    paragraph, and the supervisor reads its plan back next turn instead of
    working out what is left from the whole transcript again.
    """
    m = _PLAN.search(reply)
    if not m:
        return []
    out: List[Dict[str, str]] = []
    for raw in m.group(1).split("|"):
        text = raw.strip()
        if not text:
            continue
        state = "next"
        low = text.lower()
        for tag in ("done", "now", "next"):
            if low.startswith("[" + tag + "]"):
                state, text = tag, text[len(tag) + 2:].strip()
                break
        if text:
            out.append({"text": text[:120], "state": state})
    return out[:12]


def _plan_event(name: str, reply: str, last: List[Dict[str, str]]):
    """A plan event, but only when the plan actually changed."""
    steps = _plan_steps(reply)
    if not steps or steps == last:
        return None, last
    summary = " · ".join(
        ("done: " if s["state"] == "done" else "") + s["text"] for s in steps)
    return _event("plan", name, summary, steps=steps), steps


def _mine(name: str, reply: str, appeared: List[Dict[str, Any]],
          claimed_by: Dict[str, str]) -> List[Dict[str, Any]]:
    """Of the files that appeared, the ones this agent actually wrote.

    A before/after snapshot is exact while agents run one at a time and
    wrong the moment they run together: four agents writing at once each see
    the other three's files appear inside their own window, so each claims
    all four. That is how damage_worker came to be credited with
    servicing_results.csv.

    What distinguishes them is the agent's own account of its work. A file
    the agent names is its own; a file nobody names belongs to the run
    rather than to whoever happened to look last. `claimed_by` is shared
    across the run, so the first agent to name a file keeps it and a later
    one cannot take it.
    """
    # Every file this agent NAMES, not only the ones it names with one of
    # the authorship verbs. The pool is already limited to files that
    # changed during this agent's turn and that nobody else has claimed, so
    # naming is enough -- and a verb list is not a vocabulary an agent can
    # be relied on to use.
    said = {n.lower() for n in verify.mentioned_files(reply)}
    mine: List[Dict[str, Any]] = []
    for m in appeared:
        low = m["name"].lower()
        owner = claimed_by.get(low)
        if owner and owner != name:
            continue                    # already another agent's, by its word
        if low in said:
            claimed_by[low] = name
            mine.append(m)
        elif owner == name:
            mine.append(m)
    return mine


def _audit(name: str, reply: str, ws_dir: str,
           before: Dict[str, int], prior: Optional[Set[str]] = None,
           this_run: Optional[Set[str]] = None,
           claimed_by: Optional[Dict[str, str]] = None):
    """Check what an agent says against what is on disk.

    Two failures, neither of which the other catches. An agent can report
    writing a file it never wrote -- the harness stores the printed tool call
    as the answer, and everything downstream reads a file that is not there.
    And an agent can write a file whose contents it invented, which passes
    every existence check ever written.

    Returns (made, events, problem). `problem` is "" when the output stands.
    Applied to every agent turn that can write, not only to workers: a
    manager writes files too, and a check that runs in one place and not the
    other is a check with a hole in it.
    """
    ws = Path(ws_dir)
    events: List[Dict[str, Any]] = []
    # What actually appeared has to be known BEFORE judging the claim:
    # "you wrote nothing" and "you wrote something else" are different
    # failures, and only one of them is true at a time.
    made = [{"name": n, "bytes": b}
            for n, b in sorted(_ws_files(ws_dir).items())
            if before.get(n) != b]
    unsupported = verify.check(reply, ws, inputs=list(before),
                               produced=[m["name"] for m in made])
    if unsupported:
        # Before failing the turn: if the only thing wrong is the name on a
        # file that was genuinely written, fix the name. A clerical mismatch
        # is ours to resolve, not a question to put back to the model.
        swap = verify.adopt_mismatch(
            ws, verify.missing_outputs(reply, ws, inputs=list(before)),
            [m["name"] for m in made if m["name"] not in before])
        if swap:
            events.append(_event(
                "renamed", name,
                f"{swap[0]} -> {swap[1]} (written under the wrong name)"))
            made = [{"name": swap[1] if m["name"] == swap[0] else m["name"],
                     "bytes": m["bytes"]} for m in made]
            reply = reply.replace(swap[0], swap[1])
            unsupported = verify.check(reply, ws, inputs=list(before),
                                       produced=[m["name"] for m in made])
    if unsupported:
        events.append(_event("unverified", name, unsupported))
        return made, events, unsupported
    # An earlier run's output is not evidence. Without this, an invented
    # file could ground the next invented file and certify its own
    # successor -- the one way fabrication gets past a grounding check.
    sources = provenance.sources(ws_dir, list(before), prior or set(),
                                 this_run or set())
    for m in made:
        bad = verify.grounding_problem(ws / m["name"], sources)
        if bad:
            events.append(_event("ungrounded", name, bad))
            return made, events, bad
    if made:
        if this_run is not None:
            this_run.update(m["name"] for m in made)
        # Everything that appeared is verified and grounded above -- the
        # whole window, because an unclaimed file still has to be checked.
        # Only the credit is narrowed to what this agent says it wrote.
        ours = _mine(name, reply, made, claimed_by if claimed_by is not None
                     else {})
        if ours:
            events.append(_event("produced", name,
                                 ", ".join(m["name"] for m in ours),
                                 files=ours))
    return made, events, ""


# How much of an older result the supervisor keeps. Not a quality setting:
# the files themselves are untouched and still on disk.
_CARRY_CHARS = int_env("AGENTFORGE_CARRY_CHARS", 240)


def _condense(text: str) -> str:
    """An older result, cut to what the supervisor still needs from it."""
    out: List[str] = []
    for block in text.split("\n\n"):
        head, _, body = block.partition("\n")
        body = body.strip()
        if len(body) <= _CARRY_CHARS:
            out.append(block)
            continue
        files = ", ".join(verify.mentioned_files(body))
        cut = body[:_CARRY_CHARS].rsplit(" ", 1)[0].rstrip(" ,;:")
        line = f"{head}\n{cut}\u2026"
        if files:
            line += (f"\n[wrote {files} \u2014 in the workspace; open it if you "
                     f"need more than the above]")
        out.append(line)
    return "\n\n".join(out)


def _carry(convo: List[Dict[str, str]], reply: str, merged: str,
           prior: Optional[int],
           tail: str = "\n\nDelegate again or give FINAL.") -> int:
    """Append this turn's results, and compress the turn before it.

    A supervisor re-reads its whole conversation on every turn, so a long
    worker reply is not paid for once -- it is paid for again on every
    remaining turn of the run. Measured on the Aster run of 18 Nov: the
    supervisor's input grew from 5,100 characters on turn 1 to 20,874 on
    turn 7 and came to 70% of everything the run spent, while the actual
    output of all eight agents together was under 4,000 tokens.

    The current turn stays whole, because that is what the next decision is
    made from. Everything older keeps its opening and the names of the files
    it produced, which is all the supervisor needs: those files are in the
    shared workspace and any agent can open them.

    The second effect matters as much as the first. A supervisor that no
    longer holds a result cannot copy it into the next delegation -- and
    copying workspace contents into instructions was 9,938 characters of
    that same run, more than half its trace.

    Returns the index of the message appended, to compress next time.
    """
    convo.append({"role": "assistant", "content": reply})
    if prior is not None and 0 <= prior < len(convo):
        convo[prior]["content"] = _condense(convo[prior]["content"])
    convo.append({"role": "user", "content": merged + tail})
    return len(convo) - 1


def _event(kind: str, agent: str = "", text: str = "", **extra) -> Dict[str, Any]:
    """Every event the run emits passes through here.

    That makes it the one honest place to strip credentials: the stream to
    the browser, the rows written to the trace and the final answer are all
    downstream of it, so redacting here cannot be bypassed by adding a new
    caller later.
    """
    clean, removed = trust.redact(text)
    ev = {"kind": kind, "agent": agent, "text": clean, **extra}
    if removed:
        # Say that something was taken out. A silent redaction looks like the
        # agent simply failed to answer.
        ev["redacted"] = removed
    return ev


class Failed(str):
    """A result that did not succeed.

    It behaves as the string it always was, so every caller that formats it
    into a transcript is unaffected, but it carries the one fact a string
    cannot: that this step failed. Checkpointing needs that fact, and reading
    it back out of the text was wrong — a perfectly good answer may begin
    with "[", and a mock backend's output always does.
    """
    __slots__ = ()


class Deadline:
    """A whole run gets a wall-clock budget, not just each call.

    A hierarchy multiplies calls — a supervisor turn delegates to a manager,
    which takes its own turns, each spawning a worker — so a team can grind for
    many minutes while every individual call stays inside its timeout. When the
    budget is spent the run stops cleanly and reports what it has.
    """

    def __init__(self, seconds: int) -> None:
        self.limit = seconds
        self.start = time.monotonic()

    @property
    def spent(self) -> float:
        return time.monotonic() - self.start

    @property
    def left(self) -> float:
        return max(0.0, self.limit - self.spent) if self.limit else 1e9

    def expired(self) -> bool:
        return bool(self.limit) and self.spent >= self.limit


class Orchestrator(Protocol):
    name: str

    def create_team(self, spec: TeamSpec, owner: str = "shared") -> str: ...
    def run(self, spec: TeamSpec, message: str, owner: str = "shared",
            run_id: str = "") -> Iterator[Dict[str, Any]]: ...


# --------------------------------------------------------------------------- local
_TOOL_CALL = re.compile(r"TOOL\s*:\s*(\w+)\s*\(\s*(.*?)\s*\)", re.S)
# The instruction runs to the end of the reply, or to the next DELEGATE/FINAL
# line. It must NOT stop at the first newline: a supervisor routinely writes a
# multi-line instruction ("use these figures:" followed by the figures), and
# truncating it hands the agent a request with its content removed.
_DELEGATE = re.compile(
    r"DELEGATE\s*:\s*(\w+)\s*\|\s*(.+?)"
    r"(?=\n\s*(?:DELEGATE|FINAL|PLAN)\s*:|\Z)",
    re.S)
# The supervisor's own checklist. Not a delegation, not an answer: it is
# shown to the person and read back by the supervisor next turn, so it stops
# re-deriving what is left to do from the whole transcript every time.
_PLAN = re.compile(r"^\s*PLAN\s*:\s*(.+)$", re.M)
_FINAL = re.compile(r"FINAL\s*:\s*(.+)", re.S)


class LocalOrchestrator:
    name = "local"

    def __init__(self, runtime) -> None:
        self.runtime = runtime

    def create_team(self, spec: TeamSpec, owner: str = "shared") -> str:
        """Materialise the agents on disk (role 2) and return the team folder."""
        built = builder.build(spec, owner)
        return str(built["team_dir"])

    def _direct_reports(self, spec: TeamSpec, manager: str = "") -> List:
        """Who this manager may delegate to.

        The top supervisor leads everyone with no manager of their own; a
        managing sub-agent leads exactly the agents it lists. Each level sees
        only its own reports, so a CEO cannot reach past HR to a recruiter.
        """
        by_name = {a.name: a for a in spec.sub_agents}
        if manager:
            return [by_name[n] for n in by_name[manager].manages if n in by_name]
        managed = {n for a in spec.sub_agents for n in a.manages}
        return [a for a in spec.sub_agents if a.name not in managed]

    def _supervisor_system(self, spec: TeamSpec, manager: str = "",
                           role_prompt: str = "", goal: str = "") -> str:
        reports = self._direct_reports(spec, manager)
        roster = "\n".join(
            f"- {a.name}: {a.role}"
            + (f" — leads {', '.join(a.manages)}" if a.manages else
               f" (toolsets: {', '.join(a.toolsets) or 'none'}"
               f"{'; skills: ' + ', '.join(a.skills) if a.skills else ''})")
            for a in reports
        )
        names = {a.name for a in reports}
        rules = "\n".join(
            f"- {r.from_agent} -> {r.to_agent} when {r.when}"
            for r in spec.handoff_rules
            if r.to_agent in names) or "- use your judgement"
        return (
            f"{role_prompt or spec.main_agent.system_prompt}\n\n"
            f"GOAL: {goal or spec.main_agent.goal}\n\n"
            f"Your team:\n{roster}\n\nHandoff guidance:\n{rules}\n\n"
            "Reply with ONLY these lines and nothing else:\n"
            "PLAN: <step> | <step> | <step>        (optional, see below)\n"
            "DELEGATE: <agent_name> | <the full instruction for that agent>\n"
            "FINAL: <your complete answer to the user>\n"
            "\n"
            "Delegate when a teammate is better placed; otherwise answer "
            "with FINAL. FINAL ends the run, so never put it in the same "
            "reply as a DELEGATE.\n"
            "\n"
            "WORK THAT DOES NOT DEPEND ON OTHER WORK GOES OUT TOGETHER.\n"
            "Write one DELEGATE line per teammate, several in the same "
            "reply, and they run at the same time rather than one after "
            "another. Three teammates reading three different files have no "
            "reason to wait for each other.\n"
            "Send a teammate on its own only when it genuinely needs what "
            "another one produced: the agent that assembles a document waits "
            "for the agents whose results it assembles.\n"
            "You get every result back together, labelled, before your next "
            "turn.\n"
            "\n"
            # 9,938 characters of one run's trace were delegations, more than
            # half of everything it emitted: the supervisor was restating the
            # contents of files its teammates could already open. Each
            # restatement is paid for three times -- written once, read by the
            # worker, then re-read by the supervisor on every later turn.
            "NAME A FILE, DO NOT QUOTE IT.\n"
            "Your teammates share one workspace and can open anything in it. "
            "An instruction says which file to read and what to do with it; "
            "it never repeats what is inside. 'Using returns_analysis.md and "
            "warranty_analysis.md, build the workbook' is the whole "
            "instruction. Copying their contents into it buys nothing and is "
            "re-read on every turn that follows.\n"
            "Carry forward a decision or a constraint your teammate could not "
            "work out for itself -- never a summary of a file it is about to "
            "open.\n"
            "\n"
            "PLAN is optional and for you: one line listing the steps of "
            "this run, each prefixed [done], [now] or [next]. Restate it "
            "whenever the picture changes, so you are reading your plan "
            "rather than working it out again each turn. It is shown to the "
            "user and is not an instruction to anyone."
        )

    def _files_line(self, owner: str, spec: TeamSpec) -> str:
        """What this agent can actually open, by name.

        A worker starts inside the workspace, so a bare filename resolves —
        but only if it knows the file is there. Being told only by its
        supervisor means a file the supervisor forgot to mention is
        invisible, even though it is sitting in the agent's own directory.
        """
        try:
            names = workspace.listing(workspace.ensure(owner, spec.team_name))
        except Exception:
            return ""
        if not names:
            return ("\n\nThere are no files in your workspace. If the task "
                    "needs one, say so rather than inventing its contents.")
        return ("\n\nFiles in your workspace, openable by name exactly as "
                "written:\n" + "\n".join(f"- {n}" for n in names) +
                "\nUse these names as they are. Do not add a folder path in "
                "front of them.")

    def _worker_system_native(self, spec: TeamSpec, agent,
                              owner: str = "shared") -> str:
        """Hermes runs its own tools, so the prompt describes the job, not a protocol."""
        return (
            f"You are a sub-agent in team '{spec.team_name}'.\n"
            f"ROLE: {agent.role}\n\n{agent.system_prompt}"
            + self._files_line(owner, spec) + "\n\n"
            + trust.data_rule() + "\n"
            "Use the tools and skills available to you as needed, then return your "
            "finished result as plain text. Do not ask clarifying questions — if "
            "something is missing, state the assumption you made and continue.\n"
            # Grounding has two edges, and only one of them gets taught. An
            # agent told not to invent what is absent learns to withhold what
            # is present: on 18 Nov one dropped a due date written on the very
            # line it was reading, because an adjacent sentence made it unsure
            # the date belonged there. Reporting less than the source says is a
            # quieter error than making something up, but it is still the wrong
            # answer, and the person cannot tell which kind they are looking at.
            "Report every value that is actually in your source, as it stands. "
            "Mark something as missing or not computable only when it really is "
            "absent — being unsure what a present value means is a reason to "
            "report it and say what is unclear, never a reason to leave it out."
        )

    def _worker_system(self, spec: TeamSpec, agent) -> str:
        tools = "\n".join(
            f"- {t}: {REGISTRY.get(t).description}" for t in agent.tools if REGISTRY.get(t)
        ) or "- none"
        return (
            f"You are a sub-agent in team '{spec.team_name}'.\n"
            f"ROLE: {agent.role}\n\n{agent.system_prompt}\n\n"
            f"Tools you may call:\n{tools}\n\n"
            "To use a tool, reply with exactly: TOOL: <name>(<single argument>)\n"
            "You will then receive the result and may call another tool or answer.\n"
            "When done, reply with your result as plain text and no TOOL: line."
        )

    def run(self, spec: TeamSpec, message: str,
            owner: str = "shared", run_id: str = "") -> Iterator[Dict[str, Any]]:
        self.deadline = Deadline(int_env("AGENTFORGE_RUN_DEADLINE_S", 900))
        self.run_id = run_id
        sup = spec.main_agent
        ws = str(workspace.ensure(owner, spec.team_name))

        # Host paths are removed before the team ever sees them. A user who
        # pastes one is told, rather than quietly getting a different task
        # than the one they asked for.
        message, removed = workspace.scrub(message)
        if removed:
            yield _event("blocked", sup.name,
                         "Removed from the task, because agents only reach "
                         "this team's workspace: " + "; ".join(removed)
                         + ". Upload the file to the workspace instead.")

        # Provenance for this run. A workspace accumulates, and an earlier
        # run's output is indistinguishable from a file the person supplied
        # unless something remembers which was which.
        self._team_dir = builder.team_dir(spec.team_name, owner)
        self._this_run: Set[str] = set()
        self._plan: List[Dict[str, str]] = []
        carried: Optional[int] = None   # index of the last results message
        self._claimed: Dict[str, str] = {}      # file -> the agent that said
                                                # it wrote it, first come

        files = workspace.listing(workspace.ensure(owner, spec.team_name))
        leftovers = provenance.derived(self._team_dir, files, self._this_run)
        self._prior = set(leftovers)
        here = ("Files in the workspace: " + ", ".join(files)
                if files else "The workspace is empty.")
        if leftovers:
            # Said once, plainly: these are regenerable, and if this run is
            # meant to produce them it should, not read them.
            note = ("Left over from a previous run of this team, not "
                    "supplied by the user: " + ", ".join(leftovers)
                    + ". Treat them as regenerable output rather than as "
                      "source material, and do not rely on them as evidence.")
            here += "\n" + note
            yield _event("stale_files", sup.name, note, files=leftovers)
        convo: List[Dict[str, str]] = [
            {"role": "system", "content": self._supervisor_system(spec)
                                          + "\n\n" + here},
            {"role": "user", "content": message},
        ]
        by_name = {a.name: a for a in self._direct_reports(spec)}

        for turn in range(sup.max_turns_per_run):
            yield _event("thinking", sup.name, f"turn {turn + 1}")
            sup_dir = str(workspace.ensure(owner, spec.team_name))
            # A supervisor calls no tools: its entire prompt is built above,
            # so it can take the fast transport.
            reply = self.runtime.chat(convo, temperature=0.2,
                                      reasoning=sup.reasoning,
                                      workdir=sup_dir,
                                      role="worker", stage="supervisor",
                                      profile=profiles.for_role(owner, "worker") or "",
                                      timeout_s=sup.timeout_s, cwd=ws)

            ev, self._plan = _plan_event(sup.name, reply,
                                         getattr(self, "_plan", []))
            if ev:
                yield ev
            final = _FINAL.search(reply)
            asks = self._delegations(reply, by_name)

            if asks:
                unknown = [t for t, _ in asks if t not in by_name]
                for t_ in unknown:
                    yield _event("error", sup.name, f"unknown agent '{t_}'")
                asks = [(t_, i) for t_, i in asks if t_ in by_name]
                if not asks:
                    convo.append({"role": "assistant", "content": reply})
                    convo.append({"role": "user",
                                  "content": f"{', '.join(unknown)} not on your "
                                             f"team. Choose from: "
                                             f"{', '.join(by_name)}"})
                    continue

                for t_, instruction in asks:
                    yield _event("delegate", sup.name, instruction, to=t_)
                if len(asks) > 1:
                    yield _event("parallel", sup.name,
                                 f"{len(asks)} agents working at once: "
                                 + ", ".join(t_ for t_, _ in asks))

                done = yield from self._fanout([
                    (f"{n}:{t_}", t_,
                     (lambda a=by_name[t_], i=instruction:
                      self._run_worker(spec, a, i, owner, 1)))
                    for n, (t_, instruction) in enumerate(asks)])

                # Read back in the order delegated, so the supervisor sees a
                # stable transcript however the threads finished.
                merged = "\n\n".join(
                    f"Result from {t_}:\n{done.get(f'{n}:{t_}', '[no result]')}"
                    for n, (t_, _) in enumerate(asks))
                carried = _carry(convo, reply, merged, carried)
                if unknown:
                    convo[-1]["content"] += (f" ({', '.join(unknown)} is not on "
                                             f"your team.)")
                continue

            answer = final.group(1).strip() if final else reply.strip()
            yield _event("final", sup.name, answer)
            return

        yield _event("final", sup.name,
                     "Stopped: reached the turn limit for this run without a final answer.")

    # ------------------------------------------------------------ fan-out
    def _fanout(self, jobs: List[tuple]):
        """Run several agent generators at once and stream what they say.

        `jobs` is a list of (name, factory), each factory returning the
        generator for one delegation. Events are yielded as they arrive, so
        the interface shows every agent working rather than going quiet; the
        return value is {name: result}, which the caller reads back in the
        order it delegated, so a parallel run and a serial one produce the
        same transcript for the supervisor.

        Threads, not asyncio: the work is `subprocess.run` inside a sync
        generator, so there is nothing to await, and a thread blocked on a
        child process costs nothing.
        """
        if len(jobs) == 1:                     # the common case stays simple
            jid, _name, factory = jobs[0]
            return {jid: (yield from factory())}

        # Two jobs for the same agent cannot overlap: they would share one
        # Hermes profile and one workspace, and the second would race the
        # first over that agent's memory and session files. Same agent runs in
        # sequence; different agents run at once.
        lanes: Dict[str, List[tuple]] = {}
        for jid, name, factory in jobs:
            lanes.setdefault(name, []).append((jid, factory))

        q: "queue.Queue" = queue.Queue()
        results: Dict[str, str] = {}
        gate = threading.Semaphore(max(1, int_env("AGENTFORGE_MAX_PARALLEL", 3)))

        def pump(name: str, lane: List[tuple]) -> None:
            with gate:
                for jid, factory in lane:
                    gen = factory()
                    try:
                        while True:
                            try:
                                q.put((name, next(gen)))
                            except StopIteration as stop:
                                results[jid] = stop.value
                                break
                    except Exception as e:     # one agent failing is not fatal
                        results[jid] = Failed(f"[{name} failed: {e}]")
                        q.put((name, _event("error", name, results[jid])))
                q.put((name, None))            # this lane is finished

        threads = [threading.Thread(target=pump, args=(n, lane), daemon=True,
                                    name=f"af-{n}") for n, lane in lanes.items()]
        for t in threads:
            t.start()

        outstanding = len(threads)
        while outstanding:
            name, ev = q.get()
            if ev is None:
                outstanding -= 1
            else:
                yield ev
        for t in threads:
            t.join(timeout=5)
        return results

    def _delegations(self, reply: str, known) -> List[tuple]:
        """Every delegation in one reply, in order, ignoring any after FINAL.

        The old code took only the first match, so a supervisor that asked two
        agents at once had its second request silently dropped and had to
        spend another turn on it.
        """
        final = _FINAL.search(reply)
        cut = final.start() if final else len(reply)
        out = []
        for m in _DELEGATE.finditer(reply):
            if m.start() >= cut:
                break
            target, instruction = m.group(1).strip(), m.group(2).strip()
            if instruction:
                out.append((target, instruction))
        # The same agent twice in one turn is a duplicate, not two jobs.
        seen, unique = set(), []
        for target, instruction in out:
            if (target, instruction) in seen:
                continue
            seen.add((target, instruction))
            unique.append((target, instruction))
        return unique

    def _run_worker(self, spec: TeamSpec, agent, instruction: str,
                    owner: str = "shared", depth: int = 1):
        # Already done in an earlier attempt at this run? Reuse it rather than
        # paying for the same call twice.
        cached = store.get_step(getattr(self, "run_id", ""), agent.name,
                                instruction)
        if cached is not None:
            yield _event("reused", agent.name,
                         "taken from the earlier attempt, not re-run")
            yield _event("agent_result", agent.name, cached)
            return cached

        if agent.manages:
            result = yield from self._run_manager(spec, agent, instruction,
                                                  owner, depth)
            if result and not isinstance(result, Failed):
                store.save_step(getattr(self, "run_id", ""), agent.name,
                                instruction, result)
            return result
        if getattr(self.runtime, "supports_native_tools", False):
            result = yield from self._run_worker_native(spec, agent,
                                                        instruction, owner)
        else:
            result = yield from self._run_worker_registry(spec, agent,
                                                          instruction)
        # A failed step is not banked: a retry should try it again.
        if result and not isinstance(result, Failed):
            store.save_step(getattr(self, "run_id", ""), agent.name,
                            instruction, result)
        return result

    def _run_manager(self, spec: TeamSpec, manager, instruction: str,
                     owner: str, depth: int):
        """Run a managing agent as a supervisor over its own reports."""
        if depth >= spec.main_agent.max_delegation_depth:
            yield _event("error", manager.name,
                         f"delegation depth limit ({spec.main_agent.max_delegation_depth}) "
                         f"reached; answering directly instead of delegating")
            return (yield from self._run_worker_native(spec, manager, instruction, owner)
                    if getattr(self.runtime, "supports_native_tools", False)
                    else self._run_worker_registry(spec, manager, instruction))

        reports = {a.name: a for a in self._direct_reports(spec, manager.name)}
        yield _event("manages", manager.name, ", ".join(reports))
        dl = getattr(self, "deadline", None)
        convo = [
            {"role": "system",
             "content": self._supervisor_system(spec, manager.name,
                                                manager.system_prompt,
                                                manager.role)},
            {"role": "user", "content": instruction},
        ]
        ws_dir = str(workspace.ensure(owner, spec.team_name))
        mgr_before = _ws_files(ws_dir)
        mgr_plan: List[Dict[str, str]] = []
        carried: Optional[int] = None
        for turn in range(spec.main_agent.max_turns_per_run):
            if dl and dl.expired():
                out = Failed(f"[{manager.name} stopped: the run reached its "
                             f"time budget before this branch finished]")
                yield _event("error", manager.name, out)
                return out
            # Without this the interface shows nothing at all while a manager
            # works through its own reports, which reads as a hang.
            yield _event("thinking", manager.name,
                         f"turn {turn + 1} of {spec.main_agent.max_turns_per_run}"
                         + (f" · {dl.spent:.0f}s elapsed" if dl else ""))
            reply = self.runtime.chat(
                convo, temperature=0.2, reasoning=manager.reasoning,
                workdir=ws_dir,
                role="worker", stage="supervisor",
                profile=profiles.for_role(owner, "worker") or "",
                timeout_s=manager.timeout_s, model=manager.model,
                provider=manager.provider, cwd=ws_dir)
            # A manager writes files too. Auditing workers and not managers
            # would leave the hole exactly where the least-watched output is.
            _m, mgr_events, mgr_problem = _audit(
                manager.name, reply, ws_dir, mgr_before,
                getattr(self, "_prior", set()),
                getattr(self, "_this_run", set()),
                getattr(self, "_claimed", None))
            for e in mgr_events:
                yield e
            if _m:
                provenance.record(getattr(self, "_team_dir", ""),
                                  [m["name"] for m in _m])
            mgr_before = _ws_files(ws_dir)
            if mgr_problem:
                convo += [{"role": "assistant", "content": reply},
                          {"role": "user", "content": mgr_problem}]
                continue
            ev, mgr_plan = _plan_event(manager.name, reply, mgr_plan)
            if ev:
                yield ev
            final = _FINAL.search(reply)
            asks = self._delegations(reply, reports)
            if asks:
                unknown = [t_ for t_, _ in asks if t_ not in reports]
                asks = [(t_, i) for t_, i in asks if t_ in reports]
                if not asks:
                    convo += [{"role": "assistant", "content": reply},
                              {"role": "user",
                               "content": f"{', '.join(unknown)} do not report "
                                          f"to you. Choose from: "
                                          f"{', '.join(reports)}"}]
                    continue
                for t_, sub_instruction in asks:
                    yield _event("delegate", manager.name, sub_instruction, to=t_)
                if len(asks) > 1:
                    yield _event("parallel", manager.name,
                                 f"{len(asks)} agents working at once: "
                                 + ", ".join(t_ for t_, _ in asks))
                done = yield from self._fanout([
                    (f"{n}:{t_}", t_,
                     (lambda a=reports[t_], i=sub_instruction:
                      self._run_worker(spec, a, i, owner, depth + 1)))
                    for n, (t_, sub_instruction) in enumerate(asks)])
                merged = "\n\n".join(
                    f"Result from {t_}:\n{done.get(f'{n}:{t_}', '[no result]')}"
                    for n, (t_, _) in enumerate(asks))
                carried = _carry(convo, reply, merged, carried)
                continue
            answer = (final.group(1) if final else reply).strip()
            yield _event("agent_result", manager.name, answer)
            return answer
        out = Failed(f"[{manager.name} hit its turn limit]")
        yield _event("agent_result", manager.name, out)
        return out

    def _run_worker_native(self, spec: TeamSpec, agent, instruction: str,
                           owner: str = "shared"):
        """One Hermes call. Toolsets and skills are enforced by the runtime, not
        requested in the prompt, so the agent cannot reach past its grant."""
        if agent.model_tier == "cheap" and profiles.cheap_available():
            yield _event("model_tier", agent.name,
                         f"cheap · {profiles.CHEAP_PROVIDER}/{profiles.CHEAP_MODEL}")
        if agent.toolsets:
            yield _event("tool_grant", agent.name, ", ".join(agent.toolsets))
        if agent.skills:
            yield _event("skill_grant", agent.name, ", ".join(agent.skills))
        # --in is what Hermes resolves relative paths against, so it must be
        # the workspace -- the agent's own folder made it look for the user's
        # files inside its identity directory. The identity travels in the
        # prompt instead.
        ws_dir = str(workspace.ensure(owner, spec.team_name))
        # Attribution: the end-of-run diff can say what a run produced, but
        # not who produced it. Snapshotting around each agent is the only
        # place that knows, and "who made this" is most of what makes a
        # delivered file readable rather than a bare name.
        before_files = _ws_files(ws_dir)
        identity = builder.agent_md(spec.team_name, agent.name, owner)
        sys_text = self._worker_system_native(spec, agent, owner)
        if identity:
            sys_text += "\n\n" + identity
        try:
            out = self.runtime.chat(
                [{"role": "system", "content": sys_text},
                 {"role": "user", "content": instruction}],
                toolsets=agent.toolsets or None,
                skills=agent.skills or None,
                reasoning=agent.reasoning,
                workdir=ws_dir,
                role="worker",
                profile=profiles.for_role(owner, "worker", agent.model_tier) or "",
                timeout_s=agent.timeout_s,
                model=agent.model, provider=agent.provider,
                cwd=ws_dir,
            ).strip()
        except Exception as e:
            out = Failed(f"[{agent.name} failed: {e}]")
            yield _event("error", agent.name, out)
            return out
        # A claim is not evidence, and an existing file is not a true one.
        made, audit_events, problem = _audit(
            agent.name, out, ws_dir, before_files,
            getattr(self, "_prior", set()), getattr(self, "_this_run", set()),
            getattr(self, "_claimed", None))
        for e in audit_events:
            yield e
        if made:
            provenance.record(getattr(self, "_team_dir", ""),
                              [m["name"] for m in made])
        if problem:
            out = Failed(f"[{agent.name} produced nothing usable: {problem}]")
            yield _event("error", agent.name, out)
            return out
        leaked = workspace.escapes(out)
        if leaked:
            yield _event("blocked", agent.name,
                         "This agent named a location outside its workspace: "
                         + "; ".join(leaked))
        # Did something it read talk it into reaching for a secret?
        for f in trust.followed_injection(out):
            yield _event("blocked", agent.name,
                         f"{f['why']} — check what this agent read: "
                         f"{f['quote']}")
        yield _event("agent_result", agent.name, out)
        return out

    def _run_worker_registry(self, spec: TeamSpec, agent, instruction: str):
        convo = [
            {"role": "system", "content": self._worker_system(spec, agent)},
            {"role": "user", "content": instruction},
        ]
        last = ""
        for _ in range(4):
            reply = self.runtime.chat(convo, temperature=0.3)
            call = _TOOL_CALL.search(reply)
            if not call:
                yield _event("agent_result", agent.name, reply.strip())
                return reply.strip()
            tool, arg = call.group(1), call.group(2).strip().strip("\"'")
            if tool not in agent.tools:
                out = f"[{tool} is not in your allowed tools: {', '.join(agent.tools)}]"
            else:
                yield _event("tool_call", agent.name, f"{tool}({arg[:120]})", tool=tool)
                out = REGISTRY.call(tool, arg)
                yield _event("tool_result", agent.name, out[:400], tool=tool)
            convo.append({"role": "assistant", "content": reply})
            convo.append({"role": "user", "content": f"Tool result:\n{out[:4000]}"})
            last = out
        summary = f"(tool budget spent) last tool output:\n{last[:1000]}"
        yield _event("agent_result", agent.name, summary)
        return summary


def build_orchestrator(runtime):
    """Only one orchestrator.

    Earlier versions routed teams to an outside service over HTTP. That is
    gone: anything with its own daemon and its own runtimes would mean two
    orchestrators driving the same work. Teams run here, through Hermes.
    """
    return LocalOrchestrator(runtime)
