"""Retry a failed model call, then fall back to another model.

A single flaky call (rate limit, dropped connection, a model that returns
nothing) should not sink a whole run. Every runtime call goes through
`Resilient`, which:

1. retries the same model a couple of times, waiting a little longer each
   time;
2. then walks the team's list of fallback models ("provider/model", cheapest
   or most reliable last) and tries each once;
3. only then lets the error through.

A call that timed out is not retried on the same model, because it already
used its whole time limit; it goes straight to the fallbacks. A missing
binary or an exhausted budget cannot be fixed by trying again, so those
fail at once. Each retry and fallback is written to a per-run note list that
the orchestrator turns into trace events, so the person can see why a run
was slower or ran on another model.
"""
from __future__ import annotations

import os
import threading
import time
from typing import Any, Dict, List, Tuple

from ...runtimes.hermes import RunCancelled, _was_cancelled

_LOCK = threading.Lock()
_POLICY: Dict[str, Tuple[int, List[str]]] = {}
_NOTES: Dict[str, List[Dict[str, str]]] = {}


def _env_int(name: str, default: int) -> int:
    try:
        return max(0, int(os.getenv(name, default)))
    except ValueError:
        return default


def env_fallbacks() -> List[str]:
    raw = os.getenv("AGENTFORGE_FALLBACK_MODELS", "")
    return [m.strip() for m in raw.split(",") if m.strip()]


def set_policy(run_id: str, retries: int, fallbacks: List[str]) -> None:
    """Called once when a run starts. 0 retries means the server default."""
    if not run_id:
        return
    with _LOCK:
        _POLICY[run_id] = (retries or _env_int("AGENTFORGE_RETRIES", 1),
                           [f for f in (fallbacks or env_fallbacks()) if f])


def end(run_id: str) -> None:
    with _LOCK:
        _POLICY.pop(run_id, None)
        _NOTES.pop(run_id, None)


def drain(run_id: str) -> List[Dict[str, str]]:
    with _LOCK:
        return _NOTES.pop(run_id, [])


def _note(run_id: str, kind: str, text: str) -> None:
    if run_id:
        with _LOCK:
            _NOTES.setdefault(run_id, []).append({"kind": kind, "text": text})


def split_model(spec: str) -> Tuple[str, str]:
    """'anthropic/claude-haiku-4-5' -> (provider, model); 'm' -> ('', 'm')."""
    if "/" in spec:
        p, m = spec.split("/", 1)
        return p.strip(), m.strip()
    return "", spec.strip()


def _fatal(e: Exception) -> bool:
    text = str(e).lower()
    return ("binary not found" in text or "budget for this run" in text
            or "exhausted" in text)


def _timed_out(e: Exception) -> bool:
    return "exceeded" in str(e).lower() and "s." in str(e).lower()


class Resilient:
    def __init__(self, inner, backoff: float | None = None) -> None:
        self.inner = inner
        self.name = inner.name
        self.supports_native_tools = getattr(inner, "supports_native_tools", False)
        self.backoff = (float(os.getenv("AGENTFORGE_RETRY_BACKOFF", "2"))
                        if backoff is None else backoff)
        self.retried = 0
        self.fell_back = 0

    def __getattr__(self, name):  # begin_run, probe, ... of the wrapped runtime
        return getattr(self.inner, name)

    def _wait(self, run_id: str, seconds: float) -> None:
        end_at = time.monotonic() + seconds
        while time.monotonic() < end_at:
            if run_id and _was_cancelled(run_id):
                raise RunCancelled("cancelled while waiting to retry")
            time.sleep(min(0.25, max(0.0, end_at - time.monotonic())))

    def chat(self, messages, **kw) -> str:
        run_id = kw.get("run_id", "") or ""
        with _LOCK:
            retries, fallbacks = _POLICY.get(
                run_id, (_env_int("AGENTFORGE_RETRIES", 1), env_fallbacks()))
        label = kw.get("stage") or kw.get("role") or "call"
        last: Exception | None = None
        attempt = 0
        while attempt <= retries:
            try:
                return self.inner.chat(messages, **kw)
            except RunCancelled:
                raise
            except Exception as e:  # noqa: BLE001 - any runtime failure
                last = e
                if _fatal(e):
                    raise
                if _timed_out(e):
                    _note(run_id, "retry",
                          f"{label} timed out; moving to a fallback model")
                    break
                attempt += 1
                if attempt > retries:
                    break
                self.retried += 1
                _note(run_id, "retry",
                      f"{label} failed ({str(e)[:120]}); trying again "
                      f"({attempt}/{retries})")
                self._wait(run_id, self.backoff * attempt)
        for spec in fallbacks:
            provider, model = split_model(spec)
            self.fell_back += 1
            _note(run_id, "fallback", f"{label} is using {spec} instead")
            try:
                return self.inner.chat(messages, **{**kw, "model": model,
                                                    "provider": provider})
            except RunCancelled:
                raise
            except Exception as e:  # noqa: BLE001
                last = e
                if _fatal(e):
                    raise
        assert last is not None
        raise last

    def health(self) -> Dict[str, Any]:
        h = dict(self.inner.health())
        h["retries"] = self.retried
        h["fallbacks_used"] = self.fell_back
        fb = env_fallbacks()
        if fb:
            h["fallback_models"] = fb
        return h
