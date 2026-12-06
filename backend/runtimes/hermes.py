"""Runs the Hermes agent as a subprocess: its environment, its reply, token usage and cancelling."""
from __future__ import annotations

import json
import logging
import os
import re
import tempfile
import time
import shutil
import subprocess
import threading
import urllib.error
import urllib.request
from typing import Any, Dict, List, Optional, Protocol, Set

from ..config import int_env

_ANSI = re.compile(r"\x1b\[[0-9;?]*[a-zA-Z]")
_THINK_TAG = re.compile(r"<(think|thinking|reasoning)>.*?</\1>", re.S | re.I)
log = logging.getLogger("agentforge.hermes")

_THINK_OPEN = re.compile(r"<(think|thinking|reasoning)>.*\Z", re.S | re.I)
_THINK_CLI = re.compile(r"^\s*Thinking\.\.\..*?\.\.\.done thinking\.\s*",
                        re.S | re.I)

def strip_reasoning(text: str) -> str:

    text = _THINK_TAG.sub("", text)
    text = _THINK_CLI.sub("", text)
    text = _THINK_OPEN.sub("", text)
    return text.strip()

_BOX = re.compile(r"^[\s─-╿⠀-⣿█░▭●]*$")
_REPLY_MARKER = re.compile(r"^[\s─-╿]*(?:☤|✦)?\s*(?:Hermes|claude[\w.\-]*)\s*$",
                           re.I)

_ENV_KEEP = (
    "PATH", "PATHEXT", "SYSTEMROOT", "COMSPEC", "WINDIR",
    "TEMP", "TMP", "TMPDIR",
    "HOME", "HOMEDRIVE", "HOMEPATH", "USERPROFILE",
    "APPDATA", "LOCALAPPDATA", "PROGRAMDATA", "PROGRAMFILES",
    "LANG", "LC_ALL", "LC_CTYPE", "TERM", "TZ",
    "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE", "OS",
    "PYTHONIOENCODING", "SHELL", "USER", "USERNAME", "LOGNAME",
)

def agent_env() -> Dict[str, str]:

    keep = set(_ENV_KEEP)
    extra = os.getenv("AGENTFORGE_AGENT_ENV_KEEP", "")
    keep |= {k.strip().upper() for k in extra.split(",") if k.strip()}

    env = {k: v for k, v in os.environ.items() if k.upper() in keep}
    env.setdefault("PYTHONIOENCODING", "utf-8")
    return env

def redact_argv(argv: List[str]) -> str:

    out, skip = [], False
    for i, a in enumerate(argv):
        if skip:
            skip = False
            continue
        if a in ("-z", "--oneshot") and i + 1 < len(argv):
            out += [a, f"<prompt {len(argv[i + 1])} chars>"]
            skip = True
        else:
            out.append(a)
    return " ".join(out)

def extract_reply(raw: str) -> str:

    text = strip_reasoning(_ANSI.sub("", raw).replace("\r", ""))
    lines = text.split("\n")
    starts = [i for i, l in enumerate(lines) if _REPLY_MARKER.match(l.strip())]
    if starts:
        i = starts[-1] + 1
        block: List[str] = []
        while i < len(lines):
            s = lines[i].strip()
            if s and _BOX.match(s) and len(s) >= 3:
                break
            block.append(lines[i])
            i += 1
        candidate = "\n".join(block).strip()
        if candidate:
            return candidate

    kept = [
        l for l in lines
        if l.strip()
        and not _BOX.match(l.strip())
        and not l.lstrip().startswith(("│", "╭", "╰", "┏", "┡", "└", "┃", "❯", "✦"))
        and "Welcome to Hermes Agent" not in l
        and not re.match(r"^\s*\d+\s+tools\b", l)
    ]
    out = "\n".join(kept).strip()
    return re.sub(r"^(ASSISTANT|Assistant)\s*:\s*", "", out).strip()

def flatten(messages: List[Dict[str, str]]) -> str:

    system = "\n\n".join(m["content"] for m in messages if m["role"] == "system")
    turns = [m for m in messages if m["role"] != "system"]
    body = "\n\n".join(
        f"{'USER' if m['role'] == 'user' else 'ASSISTANT'}: {m['content']}" for m in turns
    )
    parts = []
    if system:
        parts.append("<instructions>\n" + system + "\n</instructions>")
    parts.append("<conversation>\n" + body + "\n</conversation>")
    parts.append("Reply as ASSISTANT for the final USER turn. "
                 "Output only the reply itself, with no role label and no commentary.")
    return "\n\n".join(parts)

class RunCancelled(RuntimeError):
    """Raised when a model call was killed because the run it belongs to was
    cancelled, so callers can tell this apart from a real crash or timeout."""

_PROC_LOCK = threading.Lock()
_RUNNING: Dict[str, Set["subprocess.Popen"]] = {}
_CANCELLED: Set[str] = set()

def _register(run_id: str, proc: "subprocess.Popen") -> None:
    with _PROC_LOCK:
        _RUNNING.setdefault(run_id, set()).add(proc)

def _unregister(run_id: str, proc: "subprocess.Popen") -> None:
    with _PROC_LOCK:
        procs = _RUNNING.get(run_id)
        if procs is not None:
            procs.discard(proc)
            if not procs:
                _RUNNING.pop(run_id, None)

def _was_cancelled(run_id: str) -> bool:
    with _PROC_LOCK:
        return run_id in _CANCELLED

_USAGE_LOCK = threading.Lock()
_USAGE: Dict[str, Dict[str, float]] = {}
_USAGE_FIELDS = ("input_tokens", "output_tokens", "cache_read_tokens",
                 "reasoning_tokens", "api_calls")

def _accumulate_usage(run_id: str, usage: Dict[str, Any]) -> None:
    if not run_id or not usage:
        return
    with _USAGE_LOCK:
        totals = _USAGE.setdefault(run_id, {})
        for f in _USAGE_FIELDS:
            v = usage.get(f)
            if isinstance(v, (int, float)):
                totals[f] = totals.get(f, 0) + v
        cost = usage.get("estimated_cost_usd")
        if isinstance(cost, (int, float)):
            totals["estimated_cost_usd"] = totals.get("estimated_cost_usd", 0) + cost
        status = usage.get("cost_status")
        if status and status != "unknown":
            totals["cost_status"] = status
        elif "cost_status" not in totals:
            totals["cost_status"] = status or ""

def drain_usage(run_id: str) -> Dict[str, float]:
    """Pop and return the accumulated usage totals for a run (empty dict if
    none were recorded), resetting the registry entry so a later run reusing
    the same id -- shouldn't normally happen, but costs nothing to guard --
    starts clean."""
    if not run_id:
        return {}
    with _USAGE_LOCK:
        return _USAGE.pop(run_id, {})

def peek_usage(run_id: str) -> Dict[str, float]:
    """A copy of the usage totals so far for a run, without clearing them."""
    if not run_id:
        return {}
    with _USAGE_LOCK:
        return dict(_USAGE.get(run_id, {}))

def _read_usage_file(path: str) -> Optional[Dict[str, Any]]:
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None

def cancel_process(run_id: str) -> bool:
    """Kill whatever hermes CLI process(es) are in flight for this run right
    now. Returns whether a live process was actually found and signalled --
    the cooperative check in the orchestrator is what stops a run between
    turns; this is what stops it *during* one."""
    if not run_id:
        return False
    with _PROC_LOCK:
        _CANCELLED.add(run_id)
        procs = list(_RUNNING.get(run_id, ()))
    killed = False
    for proc in procs:
        if proc.poll() is None:
            try:
                proc.terminate()
                killed = True
            except OSError:
                pass
    return killed

class Runtime(Protocol):
    name: str

    supports_native_tools: bool

    def chat(self, messages: List[Dict[str, str]], *, temperature: float = 0.3,
             max_tokens: int = 1200, **kwargs) -> str: ...

    def health(self) -> Dict[str, object]: ...

class HermesCliRuntime:
    name = "hermes-cli"

    def __init__(self) -> None:
        self.bin = os.getenv("HERMES_CLI_BIN", "hermes")
        self.provider = os.getenv("HERMES_PROVIDER", "").strip()
        self.model = os.getenv("HERMES_MODEL", "").strip()
        self.interview_toolsets = os.getenv("HERMES_INTERVIEW_TOOLSETS", "clarify").strip()
        self.interview_lean = os.getenv("HERMES_INTERVIEW_LEAN", "1") == "1"
        self.interview_model = os.getenv("HERMES_INTERVIEW_MODEL", "").strip()
        self.interview_provider = os.getenv("HERMES_INTERVIEW_PROVIDER", "").strip()
        self.worker_model = os.getenv("HERMES_WORKER_MODEL", "").strip()
        self.worker_provider = os.getenv("HERMES_WORKER_PROVIDER", "").strip()
        self.supervisor_model = os.getenv("HERMES_SUPERVISOR_MODEL", "").strip()
        self.supervisor_provider = os.getenv("HERMES_SUPERVISOR_PROVIDER", "").strip()
        self.timeout = int_env("HERMES_CLI_TIMEOUT", 900)
        self.args_template = os.getenv("HERMES_CLI_ARGS", "-z {prompt}").strip()
        self.profile = os.getenv("HERMES_PROFILE", "").strip()
        self.worker_profile = os.getenv("HERMES_WORKER_PROFILE", "").strip()

    supports_native_tools = True

    def _for_role(self, role: str, model: str, provider: str,
                  stage: str = ""):
        if stage == "supervisor":
            return (model or self.supervisor_model or self.interview_model
                    or self.model,
                    provider or self.supervisor_provider
                    or self.interview_provider or self.provider)
        if role == "interview":
            return (model or self.interview_model or self.model,
                    provider or self.interview_provider or self.provider)
        return (model or self.worker_model or self.model,
                provider or self.worker_provider or self.provider)

    def _argv(self, prompt: str, *, toolsets=None, skills=None,
              reasoning: str = "", session: str = "", workdir: str = "",
              role: str = "interview", profile: str = "",
              model: str = "", provider: str = "",
              stage: str = "") -> List[str]:
        if not profile:
            profile = self.worker_profile if role == "worker" else self.profile
        argv = [self.bin]
        if profile:
            argv += ["-p", profile]
        argv += [
            prompt if a == "{prompt}" else a.replace("{prompt}", prompt)
            for a in self.args_template.split()
        ]
        use_model, use_provider = self._for_role(role, model, provider, stage)
        if use_provider:
            argv += ["--provider", use_provider]
        if use_model:
            argv += ["--model", use_model]
        if (role == "interview" or stage == "supervisor") and not toolsets:
            argv += ["--toolsets", self.interview_toolsets]
            if self.interview_lean:
                argv.append("--ignore-rules")
        elif toolsets:
            argv += ["--toolsets", ",".join(toolsets)]
        if skills:
            argv += ["--skills", ",".join(skills)]
        if reasoning:
            argv += ["--reasoning", reasoning]
        if session:
            argv += ["--resume", session]
        if workdir:
            argv += ["--in", workdir]
        return argv

    def chat(self, messages: List[Dict[str, str]], *, temperature: float = 0.3,
             max_tokens: int = 1200, toolsets=None, skills=None,
             reasoning: str = "", session: str = "", workdir: str = "",
             role: str = "interview", profile: str = "", timeout_s: int = 0,
             model: str = "", provider: str = "", stage: str = "",
             cwd: str = "", run_id: str = "") -> str:
        argv = self._argv(flatten(messages), toolsets=toolsets, skills=skills,
                          reasoning=reasoning, session=session, workdir=workdir,
                          role=role, profile=profile, model=model,
                          provider=provider, stage=stage)
        limit = timeout_s or self.timeout
        began = time.time()

        usage_path = ""
        if any(a in ("-z", "--oneshot") for a in argv):
            fd, usage_path = tempfile.mkstemp(prefix="hermes_usage_", suffix=".json")
            os.close(fd)
            argv = argv + ["--usage-file", usage_path]

        try:
            proc = subprocess.Popen(argv, stdout=subprocess.PIPE,
                                    stderr=subprocess.PIPE, text=True,
                                    encoding="utf-8", errors="replace",
                                    env=agent_env(),
                                    cwd=(cwd if cwd and os.path.isdir(cwd) else None))
        except FileNotFoundError:
            if usage_path:
                try:
                    os.remove(usage_path)
                except OSError:
                    pass
            raise RuntimeError(f"hermes binary not found: {self.bin}")

        if run_id:
            _register(run_id, proc)
        try:
            try:
                out, err = proc.communicate(timeout=limit)
            except subprocess.TimeoutExpired:
                proc.kill()
                out, err = proc.communicate()
                if run_id and _was_cancelled(run_id):
                    raise RunCancelled(f"{self.bin} call was cancelled")
                raise RuntimeError(
                    f"hermes call exceeded {limit}s. If this agent does web research "
                    f"or many tool calls, raise its timeout_s, or HERMES_CLI_TIMEOUT.")
        finally:
            if run_id:
                _unregister(run_id, proc)
            if usage_path:
                usage = _read_usage_file(usage_path)
                if usage and run_id:
                    _accumulate_usage(run_id, usage)
                try:
                    os.remove(usage_path)
                except OSError:
                    pass

        if proc.returncode != 0:
            if run_id and _was_cancelled(run_id):
                raise RunCancelled(f"{self.bin} was cancelled")
            raise RuntimeError(
                f"hermes exited {proc.returncode}: "
                f"{(err or out).strip()[:500]}"
                f"  ·  command: {redact_argv(argv)}"
            )
        spent = time.time() - began
        who = profile or (self.worker_profile if role == "worker" else self.profile)
        log.info("hermes call role=%s profile=%s %.1fs", role, who or "-", spent)
        if spent > 20:
            log.warning("slow hermes call: %.1fs role=%s profile=%s model=%s",
                        spent, role, who or "-", model or "default")
        return extract_reply(out)

    def _label(self, role: str, stage: str = "") -> str:
        m, pr = self._for_role(role, "", "", stage)
        name = stage or role
        return f"{name}: {(pr + '/' + m).strip('/') if (m or pr) else 'config default'}"

    def health(self) -> Dict[str, object]:
        path = shutil.which(self.bin)
        if not path:
            return {"ok": False, "runtime": "hermes-cli",
                    "error": f"'{self.bin}' not on PATH"}
        try:
            p = subprocess.run([self.bin, "--version"], capture_output=True,
                               text=True, encoding="utf-8", errors="replace",
                               timeout=20)
            ver = _ANSI.sub("", (p.stdout or p.stderr)).strip().splitlines()[:1]
            return {"ok": p.returncode == 0, "runtime": "hermes-cli", "base_url": path,
                    "models": [self._label("interview"),
                               self._label("worker", "supervisor"),
                               self._label("worker")],
                    "version": ver[0] if ver else "",
                    "profile": self.profile or "(default)",
                    "worker_profile": self.worker_profile or "(same as default)"}
        except Exception as e:
            return {"ok": False, "runtime": "hermes-cli", "error": str(e)}

class HermesRuntime:
    name = "hermes"

    def __init__(self, base_url: str | None = None, model: str | None = None,
                 api_key: str | None = None) -> None:
        raw = (base_url or os.getenv("HERMES_BASE_URL", "http://127.0.0.1:1234")).rstrip("/")
        self.base_url = raw[:-3].rstrip("/") if raw.endswith("/v1") else raw
        self.model = model or os.getenv("HERMES_MODEL", "hermes")
        self.api_key = api_key or os.getenv("HERMES_API_KEY", "") or "local"

    def _post(self, path: str, payload: dict, timeout: int = 120) -> dict:
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        req = urllib.request.Request(
            self.base_url + path, data=json.dumps(payload).encode(), headers=headers
        )
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(req, timeout=timeout) as r:
            return json.loads(r.read())

    supports_native_tools = False

    def chat(self, messages: List[Dict[str, str]], *, temperature: float = 0.3,
             max_tokens: int = 1200, reasoning: str = "", model: str = "",
             **_ignored) -> str:
        data = self._post("/v1/chat/completions", {
            "model": model or self.model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": False,
        })
        msg = data["choices"][0]["message"]
        return strip_reasoning(msg.get("content") or "")

    def health(self) -> Dict[str, object]:
        try:
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            with opener.open(self.base_url + "/v1/models", timeout=5) as r:
                models = json.loads(r.read())
            ids = [m.get("id") for m in models.get("data", [])]
            return {"ok": True, "runtime": "hermes", "base_url": self.base_url, "models": ids}
        except Exception as e:
            return {"ok": False, "runtime": "hermes", "base_url": self.base_url, "error": str(e)}

class MockHermes:
    name = "mock"

    def __init__(self) -> None:
        self.turn = 0

    supports_native_tools = False

    def chat(self, messages: List[Dict[str, str]], *, temperature: float = 0.3,
             max_tokens: int = 1200, **_ignored) -> str:
        system = next((m["content"] for m in messages if m["role"] == "system"), "")
        user_turns = [m for m in messages if m["role"] == "user"]
        last = user_turns[-1]["content"] if user_turns else ""

        if "You are a sub-agent" in system:
            already_used_tool = any("Tool result:" in m["content"] for m in messages
                                    if m["role"] == "user")
            tools = re.findall(r"^- (\w+):", system, re.M)
            if tools and not already_used_tool:
                return f"TOOL: {tools[0]}(2+2)"
            return f"[mock sub-agent] result for: {last[:160]}"

        if "Your team:" in system:
            roster = re.findall(r"^- (\w+):", system, re.M)
            done = [m["content"] for m in messages
                    if m["role"] == "user" and m["content"].startswith("Result from ")]
            delegated = {re.match(r"Result from (\w+)", d).group(1) for d in done}
            pending = [a for a in roster if a not in delegated]
            if pending:
                return f"DELEGATE: {pending[0]} | handle this part: {last[:120]}"
            return (f"FINAL: [mock supervisor] merged results from "
                    f"{', '.join(roster)} for the user's request.")

        if "You are the Architect" in system:
            slots = ["outcome", "deliverable", "steps", "sources", "trigger",
                     "limits", "success"]
            answers = [m["content"] for m in user_turns]
            filled = {s: answers[i][:60] for i, s in enumerate(slots)
                      if i < len(answers)}
            missing = slots[len(answers):]
            confirmed = any(w in (answers[-1].lower() if answers else "")
                            for w in ("confirm", "build it", "go ahead", "yes"))
            progress = {"filled": filled, "missing": missing, "ready": not missing}

            if missing:
                body = (f"Thanks. Next I need the {missing[0]}:\n"
                        f"1. Can you describe the {missing[0]} you have in mind?")
            elif not confirmed:
                body = ("Here is the team I would build:\n"
                        "- supervisor — coordinates and merges the results\n"
                        "- researcher — gathers the material\n"
                        "- writer — produces the deliverable\n\n"
                        "Confirm and I will create it, or tell me what to change.")
            else:
                spec = {
                    "team_name": "requested_team",
                    "summary": f"Team for: {answers[0][:80]}",
                    "main_agent": {
                        "name": "supervisor",
                        "goal": answers[0][:200],
                        "reasoning": "high",
                        "system_prompt": "You coordinate the team and merge the "
                                         "sub-agents' results into one answer.",
                    },
                    "sub_agents": [
                        {"name": "researcher", "role": "Gathers the material",
                         "system_prompt": "You gather what the task needs and "
                                          "return concise sourced findings.",
                         "toolsets": ["web", "browser"], "reasoning": "medium",
                         "tools": ["web_search", "fetch_url"],
                         "inputs": ["query"], "outputs": ["findings"]},
                        {"name": "writer", "role": "Produces the deliverable",
                         "system_prompt": "You write the final deliverable from "
                                          "the findings you are given.",
                         "toolsets": ["file"], "skills": ["grounded-citations"],
                         "reasoning": "low", "tools": ["read_notes"],
                         "inputs": ["findings"], "outputs": ["document"]},
                    ],
                    "handoff_rules": [
                        {"from": "supervisor", "to": "researcher",
                         "when": "material is needed"},
                        {"from": "researcher", "to": "writer",
                         "when": "findings are ready"},
                    ],
                    "missing_credentials": [], "unsupported_requests": [],
                }
                body = ("Building it now.\n<spec>\n"
                        + json.dumps(spec, indent=2) + "\n</spec>")

            return body + "\n<progress>\n" + json.dumps(progress) + "\n</progress>"

        return f"[mock] {last[:200]}"

    def health(self) -> Dict[str, object]:
        return {"ok": True, "runtime": "mock", "base_url": "in-process",
                "models": ["mock-hermes"]}

_BUDGET_LOCK = threading.RLock()

class BudgetedRuntime:

    def __init__(self, inner, limit_per_run: int = 0) -> None:
        self.inner = inner
        self.name = inner.name
        self.supports_native_tools = getattr(inner, "supports_native_tools", False)
        self.limit_per_run = limit_per_run
        self.total_calls = 0
        self._run_calls = 0
        self.last_error = ""
        self.last_ok = False
        self.last_ms = 0
        self.recent_ms: List[int] = []

    def begin_run(self) -> None:
        self._run_calls = 0

    def chat(self, messages, **kw) -> str:
        with getattr(self, "_lock", _BUDGET_LOCK):
            if self.limit_per_run and self._run_calls >= self.limit_per_run:
                over = True
            else:
                over = False
                self._run_calls += 1
        if over:
            raise RuntimeError(
                f"model-call budget for this run exhausted ({self.limit_per_run} calls)"
            )
        with _BUDGET_LOCK:
            self.total_calls += 1
        t0 = time.monotonic()
        try:
            out = self.inner.chat(messages, **kw)
        except RunCancelled:
            raise
        except Exception as e:
            self.last_error = str(e)[:600]
            self.last_ok = False
            raise
        finally:
            self.last_ms = int((time.monotonic() - t0) * 1000)
            with _BUDGET_LOCK:
                self.recent_ms.append(self.last_ms)
                del self.recent_ms[:-12]
        self.last_error = ""
        self.last_ok = True
        return out

    def probe(self) -> Dict[str, Any]:
        t0 = time.monotonic()
        try:
            self.inner.chat([{"role": "user", "content": "reply with: ok"}],
                            reasoning="low", role="interview")
            ok = True
        except Exception:
            ok = False
        return {"ok": ok, "ms": int((time.monotonic() - t0) * 1000)}

    def health(self):
        h = dict(self.inner.health())
        h["calls_this_process"] = self.total_calls
        h["budget_per_run"] = self.limit_per_run or None
        h["last_call_ok"] = self.last_ok if self.total_calls else None
        h["last_call_ms"] = self.last_ms or None
        if self.recent_ms:
            h["median_call_ms"] = sorted(self.recent_ms)[len(self.recent_ms) // 2]
        if self.last_error:
            h["last_error"] = self.last_error
            h["ok"] = False
        return h

class HybridRuntime:
    name = "hybrid"
    VIA_PROXY = {"interview", "design", "supervisor"}

    def __init__(self, fast, full, stage_models=None) -> None:
        self.fast, self.full = fast, full
        self.stage_models = stage_models or {}
        self.supports_native_tools = getattr(full, "supports_native_tools", False)
        self.stage_counts: Dict[str, int] = {}

    def chat(self, messages, *, role: str = "interview", **kw) -> str:
        stage = kw.pop("stage", "") or role
        self.stage_counts[stage] = self.stage_counts.get(stage, 0) + 1
        if role in self.VIA_PROXY or stage in self.VIA_PROXY:
            for k in ("toolsets", "skills", "workdir", "profile", "session",
                      "cwd"):
                kw.pop(k, None)
            model = self.stage_models.get(stage) or self.stage_models.get(role)
            if model:
                kw["model"] = model
            try:
                return self.fast.chat(messages, role=role, **kw)
            except Exception as e:
                self._note = f"proxy unavailable, used the CLI: {e}"[:200]
                kw.pop("model", None)
                return self.full.chat(messages, role=role, stage=stage, **kw)
        return self.full.chat(messages, role=role, stage=stage, **kw)

    def health(self) -> Dict[str, Any]:
        h = dict(self.full.health())
        f = self.fast.health()
        h["runtime"] = "hybrid"
        h["interview_transport"] = "proxy" if f.get("ok") else "cli (proxy down)"
        h["proxy"] = {"ok": f.get("ok"), "base_url": f.get("base_url"),
                      "error": f.get("error")}
        if getattr(self, "_note", ""):
            h["note"] = self._note
        h["stage_models"] = self.stage_models
        h["calls_by_stage"] = self.stage_counts
        return h

def build_runtime() -> Runtime:
    transport = os.getenv("HERMES_TRANSPORT",
                          os.getenv("AGENTFORGE_RUNTIME", "cli")).lower()
    budget = int_env("AGENTFORGE_MAX_MODEL_CALLS_PER_RUN", 25)
    fallback = os.getenv("AGENTFORGE_FALLBACK_MOCK", "1") == "1"

    if transport == "mock":
        return BudgetedRuntime(MockHermes(), budget)

    if transport == "http":
        rt = HermesRuntime()
    else:
        rt = HermesCliRuntime()
        if os.getenv("HERMES_PROXY_BASE_URL", "").strip():
            default_model = (os.getenv("HERMES_PROXY_MODEL", "") or
                             os.getenv("HERMES_INTERVIEW_MODEL", ""))
            proxy = HermesRuntime(
                base_url=os.getenv("HERMES_PROXY_BASE_URL"),
                model=default_model,
                api_key=(os.getenv("HERMES_PROXY_API_KEY", "")
                         or os.getenv("OLLAMA_API_KEY", "") or "local"),
            )
            stage_models = {
                s: os.getenv(f"HERMES_MODEL_{s.upper()}", "").strip() or default_model
                for s in ("interview", "design", "supervisor")
            }
            rt = HybridRuntime(proxy, rt, stage_models)
    if fallback and not rt.health()["ok"]:
        return BudgetedRuntime(MockHermes(), budget)
    return BudgetedRuntime(rt, budget)
