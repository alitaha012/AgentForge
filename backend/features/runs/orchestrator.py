from __future__ import annotations

import queue
import threading
import re
import time
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Protocol, Set

from ...runtimes import profiles
from ...runtimes.hermes import RunCancelled
from ...security import trust
from . import feedback, resilience, verify
from ..models import routing as model_routing
from ..teams import builder
from ..workspace import jail as workspace
from ..workspace import provenance
from . import approvals
from . import repository as store
from ...config import int_env
from ..tools.registry import REGISTRY
from ..mcp import service as connectors
from ..memory import repository as memory
from ..memory import scopes as memory_scopes
from ..teams import repository as teams_repo
from ..knowledge import service as knowledge
from . import limits
from ..teams.schema import TeamSpec


def _ws_files(root: str) -> Dict[str, int]:
    try:
        return {p.name: p.stat().st_size
                for p in Path(root).iterdir()
                if p.is_file() and not workspace.is_machinery(p.name)}
    except OSError:
        return {}


def _plan_steps(reply: str) -> List[Dict[str, str]]:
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
    steps = _plan_steps(reply)
    if not steps or steps == last:
        return None, last
    summary = " · ".join(
        ("done: " if s["state"] == "done" else "") + s["text"] for s in steps)
    return _event("plan", name, summary, steps=steps), steps


def _mine(name: str, reply: str, appeared: List[Dict[str, Any]],
          claimed_by: Dict[str, str]) -> List[Dict[str, Any]]:
    said = {n.lower() for n in verify.mentioned_files(reply)}
    mine: List[Dict[str, Any]] = []
    for m in appeared:
        low = m["name"].lower()
        owner = claimed_by.get(low)
        if owner and owner != name:
            continue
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
    ws = Path(ws_dir)
    events: List[Dict[str, Any]] = []
    made = [{"name": n, "bytes": b}
            for n, b in sorted(_ws_files(ws_dir).items())
            if before.get(n) != b]
    unsupported = verify.check(reply, ws, inputs=list(before),
                               produced=[m["name"] for m in made])
    if unsupported:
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
        ours = _mine(name, reply, made, claimed_by if claimed_by is not None
                     else {})
        if ours:
            events.append(_event("produced", name,
                                 ", ".join(m["name"] for m in ours),
                                 files=ours))
    return made, events, ""


_CARRY_CHARS = int_env("AGENTFORGE_CARRY_CHARS", 240)


def _condense(text: str) -> str:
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
    convo.append({"role": "assistant", "content": reply})
    if prior is not None and 0 <= prior < len(convo):
        convo[prior]["content"] = _condense(convo[prior]["content"])
    convo.append({"role": "user", "content": merged + tail})
    return len(convo) - 1


def _event(kind: str, agent: str = "", text: str = "", **extra) -> Dict[str, Any]:
    clean, removed = trust.redact(text)
    ev = {"kind": kind, "agent": agent, "text": clean, **extra}
    if removed:
        ev["redacted"] = removed
    return ev


class Failed(str):
    __slots__ = ()


class Deadline:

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



_WORKFLOW_TEXT = {
    "sequential": (
        "\n\nTEAM WORKFLOW: SEQUENTIAL (this overrides the advice above about "
        "sending work out together).\n"
        "This team works as a pipeline. Delegate to ONE teammate per reply, in "
        "the order that the work needs, and use each result when you brief the "
        "next one. If you ask for several at once, only the first is started "
        "and the rest are held until you ask for them again."),
    "parallel": (
        "\n\nTEAM WORKFLOW: PARALLEL.\n"
        "Send every teammate whose work can start now their DELEGATE line in the "
        "same reply, so they all work at once, then combine the results. Use a "
        "later turn only for work that truly needs an earlier result."),
}


def apply_workflow(spec, asks: list) -> tuple:
    """Hold back delegations that the team's workflow does not allow yet.
    Returns (asks to start now, names held). Only 'sequential' holds work:
    it starts the first teammate asked for and defers the rest."""
    if getattr(spec, "workflow", "auto") != "sequential" or len(asks) <= 1:
        return asks, []
    return asks[:1], [t for t, _ in asks[1:]]


def held_note(held: list) -> str:
    if not held:
        return ""
    return ("\n\n(The workflow is sequential: " + ", ".join(held)
            + " not started yet. Ask for them next, one at a time.)")

class Orchestrator(Protocol):
    name: str

    def create_team(self, spec: TeamSpec, owner: str = "shared") -> str: ...
    def run(self, spec: TeamSpec, message: str, owner: str = "shared",
            run_id: str = "",
            history: Optional[List[tuple]] = None,
            context: str = "") -> Iterator[Dict[str, Any]]: ...


_TOOL_CALL = re.compile(r"TOOL\s*:\s*(\w+)\s*\(\s*(.*?)\s*\)", re.S)
# A connector tool takes a JSON object, which can itself contain ")", so it
# is read up to the last ")" rather than the first.
_CONNECTOR_CALL = re.compile(r"TOOL\s*:\s*(mcp__\w+)\s*\(\s*(.*)\s*\)", re.S)
_DELEGATE = re.compile(
    r"DELEGATE\s*:\s*(\w+)\s*\|\s*(.+?)"
    r"(?=\n\s*(?:DELEGATE|FINAL|PLAN)\s*:|\Z)",
    re.S)
_PLAN = re.compile(r"^\s*PLAN\s*:\s*(.+)$", re.M)
_FINAL = re.compile(r"FINAL\s*:\s*(.+)", re.S)


class LocalOrchestrator:
    name = "local"

    def __init__(self, runtime) -> None:
        self.runtime = limits.Guard(runtime)

    def create_team(self, spec: TeamSpec, owner: str = "shared") -> str:
        built = builder.build(spec, owner)
        return str(built["team_dir"])

    def _direct_reports(self, spec: TeamSpec, manager: str = "") -> List:
        # Deactivated agents are invisible here, so they are never offered
        # work. If a manager is switched off, its reports are no longer
        # "managed" by anyone and answer to the supervisor directly.
        by_name = {a.name: a for a in spec.sub_agents if a.active}
        if manager:
            return [by_name[n] for n in by_name[manager].manages if n in by_name]
        managed = {n for a in by_name.values() for n in a.manages}
        return [a for a in by_name.values() if a.name not in managed]

    def _route(self, agent, supervisor: bool = False) -> Dict[str, str]:
        return model_routing.for_agent(getattr(self, "_policy", "manual"),
                                       agent, supervisor)

    def _route_event(self, agent, supervisor: bool = False):
        """One trace line per agent per run saying which model the policy
        gave it. Nothing when the team picks models by hand."""
        policy = getattr(self, "_policy", "manual")
        if policy == "manual" or agent.name in getattr(self, "_routed", set()):
            return None
        self._routed.add(agent.name)
        pick = self._route(agent, supervisor)
        if not pick:
            return None
        ent = model_routing.catalogue.find(pick["model"], pick.get("provider", ""))
        price = ""
        if ent and ent.get("price_in") is not None:
            price = (f" (${ent['price_in']:g} in / ${ent['price_out']:g} out "
                     f"per million tokens)")
        return _event("model_chosen", agent.name,
                      f"{pick.get('provider', '')}/{pick['model']}{price} · {policy}")

    def _resilience_events(self, agent: str):
        for n in resilience.drain(getattr(self, "run_id", "")):
            yield _event(n["kind"], agent, n["text"])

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
        # Only the top-level supervisor talks to the user; a manager inside
        # the team is handed instructions by its own supervisor instead.
        talk = (
            "TALKING IS PART OF THE JOB.\n"
            "The user may simply talk to you: a greeting, thanks, how you "
            "are, who you are, what your team can do, or a question about "
            "something said earlier in this conversation. Answer those "
            "yourself with FINAL, warmly and in your own voice, without "
            "delegating and without starting work nobody asked for. Staying "
            "in role means staying yourself, not refusing to chat; when it "
            "helps, say briefly what the team can do for them.\n"
            "If a message mixes chat with a task, do the task and keep the "
            "friendly tone. If you cannot tell whether they want work done "
            "or just want to talk, ask one short question with FINAL rather "
            "than guessing. Earlier turns of this conversation, if any, come "
            "before the user's latest message.\n\n"
        ) if not manager else ""
        flow = _WORKFLOW_TEXT.get(getattr(spec, "workflow", "auto"), "")
        return (
            f"{role_prompt or spec.main_agent.system_prompt}\n\n"
            f"GOAL: {goal or spec.main_agent.goal}\n\n"
            f"Your team:\n{roster}\n\nHandoff guidance:\n{rules}\n\n"
            f"{talk}"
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
            + flow
        )

    def _files_line(self, owner: str, spec: TeamSpec) -> str:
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
        return (
            f"You are a sub-agent in team '{spec.team_name}'.\n"
            f"ROLE: {agent.role}\n\n{agent.system_prompt}"
            + self._files_line(owner, spec) + "\n\n"
            + trust.data_rule() + "\n"
            "Use the tools and skills available to you as needed, then return your "
            "finished result as plain text. Do not ask clarifying questions — if "
            "something is missing, state the assumption you made and continue.\n"
            "Report every value that is actually in your source, as it stands. "
            "Mark something as missing or not computable only when it really is "
            "absent — being unsure what a present value means is a reason to "
            "report it and say what is unclear, never a reason to leave it out."
        )

    def _worker_system(self, spec: TeamSpec, agent, owner: str = "shared") -> str:
        uid = connectors.user_id_for(owner)
        lines = []
        for t in agent.tools:
            if connectors.is_connector_tool(t):
                d = connectors.describe(uid, t)
                if d:
                    lines.append(f"- {t}: {d}")
            elif REGISTRY.get(t):
                lines.append(f"- {t}: {REGISTRY.get(t).description}")
        tools = "\n".join(lines) or "- none"
        return (
            f"You are a sub-agent in team '{spec.team_name}'.\n"
            f"ROLE: {agent.role}\n\n{agent.system_prompt}\n\n"
            f"Tools you may call:\n{tools}\n\n"
            "To use a tool, reply with exactly: TOOL: <name>(<single argument>)\n"
            "You will then receive the result and may call another tool or answer.\n"
            "When done, reply with your result as plain text and no TOOL: line."
        )

    def run(self, spec: TeamSpec, message: str,
            owner: str = "shared", run_id: str = "",
            history: Optional[List[tuple]] = None,
            context: str = "") -> Iterator[Dict[str, Any]]:
        lim = limits.Limits.for_agent(spec.main_agent)
        self.deadline = Deadline(int(lim.seconds))
        limits.start(run_id, lim)
        self.run_id = run_id
        sup = spec.main_agent
        ws = str(workspace.ensure(owner, spec.team_name))

        message, removed = workspace.scrub(message)
        if removed:
            yield _event("blocked", sup.name,
                         "Removed from the task, because agents only reach "
                         "this team's workspace: " + "; ".join(removed)
                         + ". Upload the file to the workspace instead.")

        self._team_dir = builder.team_dir(spec.team_name, owner)
        self._this_run: Set[str] = set()
        self._plan: List[Dict[str, str]] = []
        carried: Optional[int] = None
        self._claimed: Dict[str, str] = {}

        files = workspace.listing(workspace.ensure(owner, spec.team_name))
        leftovers = provenance.derived(self._team_dir, files, self._this_run)
        self._prior = set(leftovers)
        here = ("Files in the workspace: " + ", ".join(files)
                if files else "The workspace is empty.")
        if leftovers:
            note = ("Left over from a previous run of this team, not "
                    "supplied by the user: " + ", ".join(leftovers)
                    + ". Treat them as regenerable output rather than as "
                      "source material, and do not rely on them as evidence.")
            here += "\n" + note
            yield _event("stale_files", sup.name, note, files=leftovers)
        team_id = ""
        if run_id:
            run_row = store.get_run(run_id)
            team_id = (run_row or {}).get("team_id") or ""
        mem = memory.prompt(team_id)
        if mem:
            here += "\n\n" + mem
        actor_id = (run_row or {}).get("user_id") or "" if run_id else ""
        team_row = teams_repo.get_team(team_id) if team_id else None
        self._project = (team_row or {}).get("project") or ""
        self._project_owner = (team_row or {}).get("user_id") or ""
        wider = memory_scopes.prompt(actor_id, self._project_owner, self._project)
        if wider:
            here += "\n\n" + wider
        self._actor_id = actor_id
        told = feedback.prompt(team_id)
        if told:
            here += "\n\n" + told
        self._policy = getattr(sup, "model_policy", "manual")
        self._routed: Set[str] = set()
        resilience.set_policy(
            run_id, sup.max_retries,
            sup.fallback_models or model_routing.default_fallbacks(self._policy, spec))
        kb_line = knowledge.prompt_line(team_id)
        if kb_line:
            here += "\n\n" + kb_line
        convo: List[Dict[str, str]] = [
            {"role": "system", "content": self._supervisor_system(spec)
                                          + "\n\n" + here
                                          # What the camera and voice showed for this
                                          # message: this run only, supervisor only.
                                          + (("\n\n" + context) if context else "")},
        ]
        # Earlier turns of this chat, so "and the second one?" or "thanks,
        # now shorten it" make sense. Answers are shown the way the
        # supervisor itself writes them (FINAL: ...), keeping the format
        # it is asked to follow consistent across the whole transcript.
        for past_q, past_a in (history or []):
            convo.append({"role": "user", "content": past_q})
            convo.append({"role": "assistant", "content": f"FINAL: {past_a}"})
        convo.append({"role": "user", "content": message})
        by_name = {a.name: a for a in self._direct_reports(spec)}
        picked = self._route_event(sup, True)
        if picked:
            yield picked

        for turn in range(sup.max_turns_per_run):
            if self.deadline.expired():
                yield _event("final", sup.name,
                             "Stopped: the run reached its time budget before "
                             "finishing.")
                return
            if store.is_cancel_requested(run_id):
                yield _event("cancelled", sup.name, "Run cancelled.")
                return
            yield _event("thinking", sup.name, f"turn {turn + 1}")
            sup_dir = str(workspace.ensure(owner, spec.team_name))
            try:
                reply = self.runtime.chat(convo, temperature=0.2,
                                          reasoning=sup.reasoning,
                                          workdir=sup_dir,
                                          role="worker", stage="supervisor",
                                          **self._route(sup, True),
                                          profile=profiles.for_role(owner, "supervisor") or "",
                                          timeout_s=sup.timeout_s, cwd=ws,
                                          run_id=run_id)
            except RunCancelled:
                yield _event("cancelled", sup.name, "Run cancelled.")
                return
            yield from self._resilience_events(sup.name)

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

                asks, held = apply_workflow(spec, asks)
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

                merged = "\n\n".join(
                    f"Result from {t_}:\n{done.get(f'{n}:{t_}', '[no result]')}"
                    for n, (t_, _) in enumerate(asks))
                merged += held_note(held)
                carried = _carry(convo, reply, merged, carried)
                if unknown:
                    convo[-1]["content"] += (f" ({', '.join(unknown)} is not on "
                                             f"your team.)")
                continue

            answer = final.group(1).strip() if final else reply.strip()
            if mem or wider:
                answer, wanted = memory_scopes.extract(answer)
                for scope, text in wanted:
                    if scope == "team":
                        kept = bool(mem) and memory.add(
                            team_id, text, source="agent", run_id=run_id)
                    elif scope == "user":
                        kept = bool(actor_id) and memory_scopes.user_enabled(
                            actor_id) and memory_scopes.add(
                            "user", actor_id, "", text, "agent", run_id)
                    else:
                        kept = bool(self._project) and memory_scopes.add(
                            "project", self._project_owner, self._project,
                            text, "agent", run_id)
                    if kept:
                        yield _event("memory_saved", sup.name, text, scope=scope)
            yield _event("final", sup.name, answer)
            return

        yield _event("final", sup.name,
                     "Stopped: reached the turn limit for this run without a final answer.")

    def _fanout(self, jobs: List[tuple]):
        if len(jobs) == 1:
            jid, _name, factory = jobs[0]
            return {jid: (yield from factory())}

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
                    except Exception as e:
                        results[jid] = Failed(f"[{name} failed: {e}]")
                        q.put((name, _event("error", name, results[jid])))
                q.put((name, None))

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
        final = _FINAL.search(reply)
        cut = final.start() if final else len(reply)
        out = []
        for m in _DELEGATE.finditer(reply):
            if m.start() >= cut:
                break
            target, instruction = m.group(1).strip(), m.group(2).strip()
            if instruction:
                out.append((target, instruction))
        seen, unique = set(), []
        for target, instruction in out:
            if (target, instruction) in seen:
                continue
            seen.add((target, instruction))
            unique.append((target, instruction))
        return unique

    def _run_worker(self, spec: TeamSpec, agent, instruction: str,
                    owner: str = "shared", depth: int = 1):
        cached = store.get_step(getattr(self, "run_id", ""), agent.name,
                                instruction)
        if cached is not None:
            yield _event("reused", agent.name,
                         "taken from the earlier attempt, not re-run")
            yield _event("agent_result", agent.name, cached)
            return cached

        gated = yield from self._approval_gate(agent, instruction)
        if isinstance(gated, Failed):
            return gated
        instruction = gated

        if agent.manages:
            result = yield from self._run_manager(spec, agent, instruction,
                                                  owner, depth)
            if result and not isinstance(result, Failed):
                store.save_step(getattr(self, "run_id", ""), agent.name,
                                instruction, result)
            return result
        # An agent granted connector tools runs through the tool loop below
        # on every runtime: the native runtime executes its own toolsets and
        # knows nothing of connectors.
        # The knowledge search is a registry tool too, so it takes this path
        # for the same reason.
        has_connector = any(connectors.is_connector_tool(t)
                            or t == "search_knowledge" for t in agent.tools)
        if getattr(self.runtime, "supports_native_tools", False) and not has_connector:
            result = yield from self._run_worker_native(spec, agent,
                                                        instruction, owner)
        else:
            result = yield from self._run_worker_registry(spec, agent,
                                                          instruction, owner)
        if result and not isinstance(result, Failed):
            store.save_step(getattr(self, "run_id", ""), agent.name,
                            instruction, result)
        return result

    def _approval_gate(self, agent, instruction: str):
        """Pause for the owner's decision when this agent is marked as needing
        one. Returns the instruction to use (possibly edited), or Failed when
        the agent must not run -- rejected, expired or the run was cancelled.
        Declined work comes back as a failed step so the supervisor can
        carry on without it instead of the whole run dying."""
        run_id = getattr(self, "run_id", "")
        if not run_id or not approvals.needs_approval(run_id, agent.name):
            return instruction
        run = store.get_run(run_id) or {}
        if run.get("source") == "test":
            # Nobody is there to answer during a test, and an agent that
            # needs a person's OK must not act just because it was tested.
            why = "skipped: approvals can't be given during a test run"
            yield _event("approval_decided", agent.name, why,
                         status="expired")
            return Failed(f"[{agent.name} was not run -- {why}]")
        aid = approvals.request(run_id, agent.name, instruction)
        yield _event("approval_requested", agent.name, instruction,
                     approval_id=aid)
        row = yield from self._wait_for_approval(aid, run_id)
        if row["status"] == "approved":
            edited = (row.get("edited") or "").strip()
            yield _event("approval_decided", agent.name,
                         "approved with an edited instruction" if edited
                         else "approved", approval_id=aid, status="approved")
            return edited or instruction
        note = (row.get("note") or "").strip()
        why = ("rejected" if row["status"] == "rejected"
               else "approval expired")
        if note:
            why += f": {note}"
        yield _event("approval_decided", agent.name, why, approval_id=aid,
                     status=row["status"])
        return Failed(f"[{agent.name} was not run -- {why}]")

    def _wait_for_approval(self, aid: str, run_id: str):
        # Wait in short slices so the stream can show a sign of life; a
        # silent connection can be dropped by a proxy while a human thinks.
        deadline = time.monotonic() + approvals.timeout_s()
        while True:
            left = deadline - time.monotonic()
            row = approvals.wait(aid, run_id, timeout=max(0.0, min(left, 20)),
                                 expire_on_timeout=False)
            if row["status"] != "pending":
                return row
            if left <= 0:
                return approvals.expire(aid)
            yield _event("approval_waiting", "", "")

    def _run_manager(self, spec: TeamSpec, manager, instruction: str,
                     owner: str, depth: int):
        if depth >= spec.main_agent.max_delegation_depth:
            yield _event("error", manager.name,
                         f"delegation depth limit ({spec.main_agent.max_delegation_depth}) "
                         f"reached; answering directly instead of delegating")
            return (yield from self._run_worker_native(spec, manager, instruction, owner)
                    if getattr(self.runtime, "supports_native_tools", False)
                    else self._run_worker_registry(spec, manager, instruction, owner))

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
            if store.is_cancel_requested(getattr(self, "run_id", "")):
                out = Failed(f"[{manager.name} stopped: the run was cancelled]")
                yield _event("cancelled", manager.name, out)
                return out
            picked = self._route_event(manager)
            if picked:
                yield picked
            yield _event("thinking", manager.name,
                         f"turn {turn + 1} of {spec.main_agent.max_turns_per_run}"
                         + (f" · {dl.spent:.0f}s elapsed" if dl else ""))
            try:
                reply = self.runtime.chat(
                    convo, temperature=0.2, reasoning=manager.reasoning,
                    workdir=ws_dir,
                    role="worker", stage="supervisor",
                    profile=profiles.for_role(owner, "supervisor") or "",
                    timeout_s=manager.timeout_s, **self._route(manager),
                    cwd=ws_dir,
                    run_id=getattr(self, "run_id", ""))
            except RunCancelled:
                out = Failed(f"[{manager.name} stopped: the run was cancelled]")
                yield _event("cancelled", manager.name, out)
                return out
            yield from self._resilience_events(manager.name)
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
                asks, held = apply_workflow(spec, asks)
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
                merged += held_note(held)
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
        if agent.model_tier == "cheap" and profiles.cheap_available():
            yield _event("model_tier", agent.name,
                         f"cheap · {profiles.CHEAP_PROVIDER}/{profiles.CHEAP_MODEL}")
        if agent.toolsets:
            yield _event("tool_grant", agent.name, ", ".join(agent.toolsets))
        if agent.skills:
            yield _event("skill_grant", agent.name, ", ".join(agent.skills))
        ws_dir = str(workspace.ensure(owner, spec.team_name))
        before_files = _ws_files(ws_dir)
        identity = builder.agent_md(spec.team_name, agent.name, owner)
        sys_text = self._worker_system_native(spec, agent, owner)
        if identity:
            sys_text += "\n\n" + identity
        picked = self._route_event(agent)
        if picked:
            yield picked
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
                **self._route(agent),
                cwd=ws_dir,
                run_id=getattr(self, "run_id", ""),
            ).strip()
        except RunCancelled:
            out = Failed(f"[{agent.name} stopped: the run was cancelled]")
            yield _event("cancelled", agent.name, out)
            return out
        except Exception as e:
            yield from self._resilience_events(agent.name)
            out = Failed(f"[{agent.name} failed: {e}]")
            yield _event("error", agent.name, out)
            return out
        yield from self._resilience_events(agent.name)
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
        for f in trust.followed_injection(out):
            yield _event("blocked", agent.name,
                         f"{f['why']} — check what this agent read: "
                         f"{f['quote']}")
        yield _event("agent_result", agent.name, out)
        return out

    def _run_worker_registry(self, spec: TeamSpec, agent, instruction: str,
                             owner: str = "shared"):
        uid = connectors.user_id_for(owner)
        convo = [
            {"role": "system", "content": self._worker_system(spec, agent, owner)},
            {"role": "user", "content": instruction},
        ]
        last = ""
        picked = self._route_event(agent)
        if picked:
            yield picked
        for _ in range(4):
            reply = self.runtime.chat(convo, temperature=0.3,
                                      run_id=getattr(self, "run_id", ""),
                                      **self._route(agent))
            yield from self._resilience_events(agent.name)
            call = _CONNECTOR_CALL.search(reply) or _TOOL_CALL.search(reply)
            if not call:
                yield _event("agent_result", agent.name, reply.strip())
                return reply.strip()
            tool, arg = call.group(1), call.group(2).strip().strip("\"'")
            if tool not in agent.tools:
                out = f"[{tool} is not in your allowed tools: {', '.join(agent.tools)}]"
            else:
                yield _event("tool_call", agent.name, f"{tool}({arg[:120]})", tool=tool)
                if connectors.is_connector_tool(tool):
                    out = connectors.call(uid, tool, arg)
                else:
                    out = REGISTRY.call(tool, arg, run_id=getattr(self, "run_id", ""))
                yield _event("tool_result", agent.name, out[:400], tool=tool)
            convo.append({"role": "assistant", "content": reply})
            convo.append({"role": "user", "content": f"Tool result:\n{out[:4000]}"})
            last = out
        summary = f"(tool budget spent) last tool output:\n{last[:1000]}"
        yield _event("agent_result", agent.name, summary)
        return summary


def build_orchestrator(runtime):
    return LocalOrchestrator(runtime)
