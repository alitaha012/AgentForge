"""Per-run limits: time, model calls, tokens and cost.

A team can set its own caps (Limits tab); anything left at 0 falls back to
the server default from the environment, and 0 there means "no cap".

Every model call goes through `Guard`, which wraps the runtime once. Before
a call it asks the run's budget whether anything is used up; if so it does
not call the model and instead returns a plain "Stopped: ..." message. The
supervisor treats that as its answer and workers hand it back as their
result, so the run winds down through the normal path without any new
control flow, and the reason is saved on the run.
"""
from __future__ import annotations

import os
import threading
import time
from dataclasses import dataclass
from typing import Any, Dict, Optional

FIELDS = ("max_run_seconds", "max_model_calls", "max_run_tokens", "max_run_cost_usd")


def _env_num(name: str, default: float) -> float:
    try:
        return max(0.0, float(os.getenv(name, default)))
    except ValueError:
        return default


@dataclass
class Limits:
    seconds: float = 0
    calls: int = 0
    tokens: int = 0
    cost: float = 0.0

    @classmethod
    def defaults(cls) -> "Limits":
        return cls(seconds=_env_num("AGENTFORGE_RUN_DEADLINE_S", 900),
                   calls=int(_env_num("AGENTFORGE_MAX_MODEL_CALLS", 80)),
                   tokens=int(_env_num("AGENTFORGE_MAX_RUN_TOKENS", 0)),
                   cost=_env_num("AGENTFORGE_MAX_RUN_COST_USD", 0))

    @classmethod
    def for_agent(cls, main: Any) -> "Limits":
        d = cls.defaults()
        return cls(
            seconds=getattr(main, "max_run_seconds", 0) or d.seconds,
            calls=getattr(main, "max_model_calls", 0) or d.calls,
            tokens=getattr(main, "max_run_tokens", 0) or d.tokens,
            cost=getattr(main, "max_run_cost_usd", 0) or d.cost)


def estimate_tokens(text: str) -> int:
    return max(1, len(text or "") // 4)


class Budget:
    def __init__(self, limits: Limits) -> None:
        self.limits = limits
        self.start = time.monotonic()
        self.calls = 0
        self.est_tokens = 0
        self.reason = ""
        self._lock = threading.Lock()

    def real_usage(self, run_id: str) -> Dict[str, float]:
        try:
            from ...runtimes.hermes import peek_usage
            return peek_usage(run_id)
        except Exception:
            return {}

    def tokens(self, run_id: str) -> int:
        real = self.real_usage(run_id)
        got = int((real.get("input_tokens") or 0) + (real.get("output_tokens") or 0))
        return got or self.est_tokens

    def check(self, run_id: str) -> str:
        """The reason the run must stop now, or '' if it may go on."""
        with self._lock:
            if self.reason:
                return self.reason
            lim = self.limits
            if lim.seconds and time.monotonic() - self.start >= lim.seconds:
                self.reason = f"it used its time limit ({int(lim.seconds)}s)"
            elif lim.calls and self.calls >= lim.calls:
                self.reason = f"it used its model-call limit ({lim.calls} calls)"
            elif lim.tokens and self.tokens(run_id) >= lim.tokens:
                self.reason = f"it used its token limit ({lim.tokens:,} tokens)"
            elif lim.cost:
                spent = float(self.real_usage(run_id).get("estimated_cost_usd") or 0)
                if spent >= lim.cost:
                    self.reason = f"it reached its cost limit (${lim.cost:.2f})"
            return self.reason

    def add(self, sent: str, got: str) -> None:
        with self._lock:
            self.calls += 1
            self.est_tokens += estimate_tokens(sent) + estimate_tokens(got)


_BUDGETS: Dict[str, Budget] = {}
_LOCK = threading.Lock()


def start(run_id: str, limits: Limits) -> Optional[Budget]:
    if not run_id:
        return None
    b = Budget(limits)
    with _LOCK:
        _BUDGETS[run_id] = b
    return b


def get(run_id: str) -> Optional[Budget]:
    with _LOCK:
        return _BUDGETS.get(run_id)


def finish(run_id: str) -> Optional[Budget]:
    with _LOCK:
        return _BUDGETS.pop(run_id, None)


def stop_text(reason: str) -> str:
    return (f"Stopped: this run was cut short because {reason}. "
            "Raise the limit in the team's Limits tab to let it go further.")


class Guard:
    """Wraps a runtime so every chat() call is counted and checked."""

    def __init__(self, runtime: Any) -> None:
        self._rt = runtime

    def __getattr__(self, name: str) -> Any:
        return getattr(self._rt, name)

    def chat(self, messages, **kw) -> str:
        run_id = kw.get("run_id") or ""
        b = get(run_id)
        if b is None:
            return self._rt.chat(messages, **kw)
        reason = b.check(run_id)
        if reason:
            return stop_text(reason)
        reply = self._rt.chat(messages, **kw)
        b.add("".join(str(m.get("content", "")) for m in messages), reply or "")
        return reply
