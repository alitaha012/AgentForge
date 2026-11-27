from __future__ import annotations

from typing import List, Optional
from pydantic import BaseModel, Field, field_validator


REASONING_LEVELS = {"none", "minimal", "low", "medium", "high", "xhigh", "max", "ultra"}
MODEL_TIERS = {"cheap", "capable"}
# How the supervisor sends work out. auto: it decides (independent work goes
# out together, dependent work waits). sequential: one teammate at a time, in
# a pipeline. parallel: everything that can run goes out in the same turn.
WORKFLOWS = ("auto", "sequential", "parallel")
# What happens to feedback people leave on runs. auto: the team uses it on its
# next run. review: it waits until the owner approves it.
LEARNING_MODES = ("auto", "review")


class SubAgent(BaseModel):
    name: str
    nickname: str = ""
    role: str
    system_prompt: str
    personality: str = ""
    memory_enabled: bool = True
    # Which part of the company this agent belongs to (Sales, Research...).
    # Free text; agents with the same name share a department.
    department: str = ""
    # A deactivated agent keeps its settings and files but is left out of
    # the roster, so nobody can hand it work until it is switched back on.
    active: bool = True
    toolsets: List[str] = Field(default_factory=list)
    skills: List[str] = Field(default_factory=list)
    reasoning: str = "medium"
    timeout_s: int = 0
    model: str = ""
    provider: str = ""
    model_tier: str = "capable"
    manages: List[str] = Field(default_factory=list)
    tools: List[str] = Field(default_factory=list)
    inputs: List[str] = Field(default_factory=list)
    outputs: List[str] = Field(default_factory=list)

    @field_validator("reasoning")
    @classmethod
    def level(cls, v: str) -> str:
        v = (v or "medium").strip().lower()
        return v if v in REASONING_LEVELS else "medium"

    @field_validator("model_tier")
    @classmethod
    def tier(cls, v: str) -> str:
        v = (v or "capable").strip().lower()
        return v if v in MODEL_TIERS else "capable"

    @field_validator("name")
    @classmethod
    def slug(cls, v: str) -> str:
        v = v.strip().lower().replace(" ", "_").replace("-", "_")
        if not v.isidentifier():
            raise ValueError(f"agent name not usable as an identifier: {v!r}")
        return v

    @field_validator("nickname", "personality")
    @classmethod
    def trim(cls, v: str) -> str:
        return (v or "").strip()[:400]

    @field_validator("department")
    @classmethod
    def dept(cls, v: str) -> str:
        return " ".join((v or "").split())[:40]

    @property
    def display(self) -> str:
        return self.nickname or self.name


class MainAgent(BaseModel):
    name: str = "supervisor"
    nickname: str = ""
    goal: str
    system_prompt: str
    personality: str = ""
    memory_enabled: bool = True
    routing_policy: str = "delegate_by_capability"
    reasoning: str = "high"
    timeout_s: int = 0
    max_delegation_depth: int = 2
    max_turns_per_run: int = 8
    # Run limits; 0 means use the server default (see runs/limits.py).
    max_run_seconds: int = Field(default=0, ge=0, le=7200)
    max_model_calls: int = Field(default=0, ge=0, le=1000)
    max_run_tokens: int = Field(default=0, ge=0, le=50_000_000)
    max_run_cost_usd: float = Field(default=0.0, ge=0, le=10_000)
    # When a model call fails: how many times to retry the same model (0 =
    # server default), then which models to try instead, as "provider/model".
    # How models are chosen: manual (as given), cheapest, balanced or best.
    model_policy: str = "manual"
    max_retries: int = Field(default=0, ge=0, le=5)
    fallback_models: List[str] = Field(default_factory=list)

    @field_validator("model_policy")
    @classmethod
    def policy(cls, v: str) -> str:
        v = (v or "manual").strip().lower()
        return v if v in ("manual", "cheapest", "balanced", "best") else "manual"

    @field_validator("fallback_models")
    @classmethod
    def clean_fallbacks(cls, v: List[str]) -> List[str]:
        return [m.strip() for m in (v or []) if m and m.strip()][:5]

    @field_validator("reasoning")
    @classmethod
    def level(cls, v: str) -> str:
        v = (v or "high").strip().lower()
        return v if v in REASONING_LEVELS else "high"


class HandoffRule(BaseModel):
    from_agent: str = Field(alias="from")
    to_agent: str = Field(alias="to")
    when: str

    model_config = {"populate_by_name": True}


class Schedule(BaseModel):
    """When a team should run itself, with no one clicking anything --
    the "on a schedule" answer the interview already asks for (trigger
    slot), finally given somewhere to live and something to act on it.
    Days are Python's datetime.weekday() numbering: 0=Monday..6=Sunday.
    Fires in the server's own local time, not a per-user timezone."""
    enabled: bool = False
    hour: int = 7
    minute: int = 0
    days: List[int] = Field(default_factory=lambda: list(range(7)))
    message: str = ""

    @field_validator("hour")
    @classmethod
    def clamp_hour(cls, v: int) -> int:
        return max(0, min(23, v))

    @field_validator("minute")
    @classmethod
    def clamp_minute(cls, v: int) -> int:
        return max(0, min(59, v))

    @field_validator("days")
    @classmethod
    def valid_days(cls, v: List[int]) -> List[int]:
        days = sorted({d for d in v if 0 <= d <= 6})
        return days or list(range(7))

    @field_validator("message")
    @classmethod
    def trim_message(cls, v: str) -> str:
        return (v or "").strip()[:4000]


class TeamSpec(BaseModel):
    team_name: str
    summary: str = ""
    main_agent: MainAgent
    sub_agents: List[SubAgent] = Field(default_factory=list)
    handoff_rules: List[HandoffRule] = Field(default_factory=list)
    missing_credentials: List[str] = Field(default_factory=list)
    unsupported_requests: List[str] = Field(default_factory=list)
    schedule: Schedule = Field(default_factory=Schedule)
    workflow: str = "auto"
    learning: str = "auto"

    @field_validator("learning")
    @classmethod
    def learn(cls, v: str) -> str:
        v = (v or "auto").strip().lower()
        return v if v in LEARNING_MODES else "auto"

    @field_validator("workflow")
    @classmethod
    def flow(cls, v: str) -> str:
        v = (v or "auto").strip().lower()
        return v if v in WORKFLOWS else "auto"

    @field_validator("team_name")
    @classmethod
    def slug(cls, v: str) -> str:
        return v.strip().lower().replace(" ", "_").replace("-", "_")


class ValidationIssue(BaseModel):
    level: str
    message: str


_SKILL_IS_REALLY_A_TOOLSET = {
    "file": ("file_read", "file_write", "read_file", "write_file", "filesystem",
             "file_access", "csv_read", "csv_analytics", "csv_analysis"),
    "web": ("web_search", "search", "websearch", "internet_search",
            "web_browsing", "news_search"),
    "code_execution": ("data_calculation", "calculation", "compute", "python",
                       "code", "math", "analytics", "data_analysis"),
    "vision": ("image_analysis", "image_read", "ocr", "photo_analysis",
               "vision_analysis"),
    "browser": ("browser_automation", "navigate", "scraping"),
}


def _skill_hint(name: str, known: set) -> str:
    flat = name.strip().lower().replace("-", "_")
    for toolset, aliases in _SKILL_IS_REALLY_A_TOOLSET.items():
        if flat in aliases:
            return (f" That is not a skill — it is the '{toolset}' toolset. "
                    f"Put '{toolset}' in toolsets and leave it out of skills.")
    dashed = flat.replace("_", "-")
    near = [k for k in sorted(known) if dashed in k or k in dashed]
    if near:
        return f" Did you mean '{near[0]}'?"
    return (" Skills are optional: leave the field empty unless a listed "
            "skill applies.")


def org_errors(spec: "TeamSpec") -> List[str]:
    errs: List[str] = []
    names = {a.name for a in spec.sub_agents}
    by_name = {a.name: a for a in spec.sub_agents}

    boss_of: dict = {}
    for a in spec.sub_agents:
        for r in a.manages:
            if r == a.name:
                errs.append(f"{a.name} manages itself")
            elif r not in names:
                errs.append(f"{a.name} manages unknown agent '{r}'")
            elif r in boss_of:
                errs.append(f"{r} is managed by both {boss_of[r]} and {a.name}")
            else:
                boss_of[r] = a.name

    tops = [a.name for a in spec.sub_agents if a.name not in boss_of]
    if spec.sub_agents and not tops:
        errs.append("every agent has a manager, so the chart is a cycle")
    seen_depth: dict = {}

    def walk(name: str, depth: int, path: tuple) -> None:
        if name in path:
            errs.append("management cycle: " + " -> ".join(path + (name,)))
            return
        seen_depth[name] = max(seen_depth.get(name, 0), depth)
        for r in by_name[name].manages:
            if r in by_name:
                walk(r, depth + 1, path + (name,))

    for top in tops:
        walk(top, 1, ())

    limit = spec.main_agent.max_delegation_depth
    too_deep = [n for n, d in seen_depth.items() if d > limit]
    if too_deep:
        errs.append(f"{', '.join(sorted(too_deep))} sit deeper than "
                    f"max_delegation_depth ({limit}); raise it or flatten")
    unreached = names - set(seen_depth)
    if unreached:
        errs.append(f"unreachable agents: {', '.join(sorted(unreached))}")
    return errs


GENERAL = "General"


def org_chart(spec: "TeamSpec") -> dict:
    """The company as a tree plus its departments, for the org-chart view."""
    by_name = {a.name: a for a in spec.sub_agents}
    managed = {r for a in spec.sub_agents for r in a.manages if r in by_name}

    def node(a, seen=()) -> dict:
        return {
            "name": a.name, "nickname": a.nickname, "role": a.role,
            "department": a.department or GENERAL, "active": a.active,
            "children": [node(by_name[r], seen + (a.name,)) for r in a.manages
                         if r in by_name and r not in seen],
        }

    depts: dict = {}
    for a in spec.sub_agents:
        depts.setdefault(a.department or GENERAL, []).append(a.name)
    sup = spec.main_agent
    return {
        "team": spec.team_name,
        "root": {"name": sup.name, "nickname": sup.nickname, "role": sup.goal,
                 "department": "Leadership", "active": True,
                 "children": [node(a) for a in spec.sub_agents
                              if a.name not in managed]},
        "departments": [{"name": d, "agents": names}
                        for d, names in sorted(depts.items())],
    }


def validate_spec(spec: TeamSpec, registry) -> List[ValidationIssue]:
    issues: List[ValidationIssue] = []

    if not spec.sub_agents:
        issues.append(ValidationIssue(level="error", message="team has no sub-agents"))
    elif not any(a.active for a in spec.sub_agents):
        issues.append(ValidationIssue(
            level="error",
            message="every sub-agent is deactivated; keep at least one active"))

    for msg in org_errors(spec):
        issues.append(ValidationIssue(level="error", message=msg))

    issues.extend(grant_warnings(spec))

    names = [a.name for a in spec.sub_agents]
    for n in set(names):
        if names.count(n) > 1:
            issues.append(ValidationIssue(level="error", message=f"duplicate sub-agent name: {n}"))
    if spec.main_agent.name in names:
        issues.append(
            ValidationIssue(level="error", message="main agent shares a name with a sub-agent")
        )

    known = set(registry.tool_names())
    known_toolsets = set(registry.toolset_names())
    known_skills = set(getattr(registry, "skill_names", lambda: [])())
    for a in spec.sub_agents:
        for t in a.tools:
            # Connector tools belong to whoever owns the team, so they are
            # checked against that owner's connectors when a run starts.
            if t not in known and not t.startswith("mcp__"):
                issues.append(
                    ValidationIssue(
                        level="error", message=f"{a.name} requests unknown tool '{t}'"
                    )
                )
        for ts in a.toolsets:
            if known_toolsets and ts not in known_toolsets:
                issues.append(
                    ValidationIssue(
                        level="error",
                        message=f"{a.name} requests unknown Hermes toolset '{ts}'",
                    )
                )
        for sk in a.skills:
            if known_skills and sk not in known_skills:
                issues.append(
                    ValidationIssue(
                        level="error",
                        message=f"{a.name} requests unknown Hermes skill "
                                f"'{sk}'.{_skill_hint(sk, known_skills)}",
                    )
                )
        if a.memory_enabled and a.toolsets and "file" not in a.toolsets:
            issues.append(ValidationIssue(
                level="warning",
                message=f"{a.name} has its own memory but no 'file' toolset, so "
                        f"it cannot read or write it"))
        if a.manages and a.model_tier == "cheap":
            issues.append(ValidationIssue(
                level="error",
                message=f"{a.name} leads other agents, so it cannot run on the "
                        f"cheap tier: a small model breaks the delegation protocol"))
        if a.manages and a.toolsets:
            issues.append(ValidationIssue(
                level="warning",
                message=f"{a.name} manages {len(a.manages)} agents but also holds "
                        f"toolsets; managers should delegate, not do the work"))
        if len(a.system_prompt) < 30:
            issues.append(
                ValidationIssue(level="warning", message=f"{a.name} has a very thin system prompt")
            )

    for a in spec.sub_agents:
        if a.timeout_s and a.timeout_s > 3600:
            issues.append(ValidationIssue(
                level="error", message=f"{a.name} timeout_s above one hour"))
        if a.toolsets and {"web", "browser"} & set(a.toolsets) and \
                0 < a.timeout_s < 300:
            issues.append(ValidationIssue(
                level="warning",
                message=f"{a.name} does web work with only {a.timeout_s}s"))

    for r in spec.handoff_rules:
        for side in (r.from_agent, r.to_agent):
            if side != spec.main_agent.name and side not in names:
                issues.append(
                    ValidationIssue(
                        level="error", message=f"handoff rule references unknown agent '{side}'"
                    )
                )

    for cred in registry.missing_credentials(
        {t for a in spec.sub_agents for t in a.tools}
    ):
        issues.append(
            ValidationIssue(level="warning", message=f"credential not configured: {cred}")
        )

    if spec.main_agent.max_delegation_depth > 5:
        issues.append(
            ValidationIssue(level="error", message="max_delegation_depth above 4 risks loops")
        )

    return issues


def grant_warnings(spec: "TeamSpec") -> List[ValidationIssue]:
    import os
    from ...security.trust import grant_conflicts
    strict = os.getenv("AGENTFORGE_STRICT_GRANTS", "0") == "1"
    out: List[ValidationIssue] = []
    for a in [spec.main_agent, *spec.sub_agents]:
        for level, msg in grant_conflicts(a):
            out.append(ValidationIssue(level="error" if strict else level,
                                       message=msg))
    return out


def remove_agent(spec: "TeamSpec", name: str) -> List[str]:
    victim = next((a for a in spec.sub_agents if a.name == name), None)
    if victim is None:
        raise KeyError(name)

    notes: List[str] = []
    boss = next((a for a in spec.sub_agents if name in a.manages), None)

    if victim.manages:
        orphans = list(victim.manages)
        if boss is not None:
            for r in orphans:
                if r not in boss.manages:
                    boss.manages.append(r)
            notes.append(f"{', '.join(orphans)} now report to {boss.name}")
        else:
            notes.append(f"{', '.join(orphans)} now report to "
                         f"{spec.main_agent.name} directly")

    for a in spec.sub_agents:
        if name in a.manages:
            a.manages = [r for r in a.manages if r != name]

    dropped = [r for r in spec.handoff_rules
               if r.from_agent == name or r.to_agent == name]
    if dropped:
        spec.handoff_rules = [r for r in spec.handoff_rules if r not in dropped]
        notes.append(f"{len(dropped)} handoff rule(s) naming {name} removed")

    spec.sub_agents = [a for a in spec.sub_agents if a.name != name]
    return notes


def clone_agent(spec: "TeamSpec", source: str, new_name: str = "",
                nickname: str = "") -> "SubAgent":
    """Add a copy of a sub-agent to the team and return it. The copy gets a
    free name, keeps the original's role, prompt, tools and model, leads
    nobody, and reports to the same manager as the original (or to the
    supervisor when the original did)."""
    src = next((a for a in spec.sub_agents if a.name == source), None)
    if src is None:
        raise KeyError(source)
    taken = {a.name for a in spec.sub_agents} | {spec.main_agent.name}
    base = (new_name or f"{src.name}_copy").strip().lower().replace(" ", "_").replace("-", "_")
    if not base.isidentifier():
        raise ValueError(f"not usable as an agent name: {new_name!r}")
    if new_name and base in taken:
        raise ValueError(f"an agent called {base} already exists")
    name, n = base, 2
    while name in taken:
        name, n = f"{base}_{n}", n + 1
    data = src.model_dump(by_alias=True)
    data.update(name=name, manages=[], active=True,
                nickname=(nickname or (f"{src.display} (copy)")).strip()[:400])
    copy = SubAgent.model_validate(data)
    spec.sub_agents.append(copy)
    for a in spec.sub_agents:
        if src.name in a.manages and a is not copy:
            a.manages.append(name)
    return copy
