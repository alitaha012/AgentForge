"""Hermes profiles, one per role, created on demand with the model each role should use."""
from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
import threading
from typing import Dict, List, Optional, Set

PROFILE_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")

MODE = os.getenv("HERMES_PROFILE_MODE", "per_user").lower()
PREFIX = os.getenv("HERMES_PROFILE_PREFIX", "af").strip().lower() or "af"
CLONE_FROM = os.getenv("HERMES_PROFILE_CLONE_FROM", "default").strip()
WORKER_SUBPROFILE = os.getenv("HERMES_WORKER_SUBPROFILE", "1") == "1"

CHEAP_MODEL = os.getenv("HERMES_CHEAP_MODEL", "").strip()
CHEAP_PROVIDER = os.getenv("HERMES_CHEAP_PROVIDER", "ollama").strip()

WORKER_MODEL = os.getenv("HERMES_WORKER_MODEL", "").strip()
WORKER_PROVIDER = os.getenv("HERMES_WORKER_PROVIDER", "").strip()
_LOCAL_ENDPOINTS = {"ollama": "http://127.0.0.1:11434/v1",
                    "lmstudio": "http://127.0.0.1:1234/v1"}
WORKER_BASE_URL = (os.getenv("HERMES_WORKER_BASE_URL", "").strip()
                   or _LOCAL_ENDPOINTS.get(WORKER_PROVIDER, ""))
CHEAP_BASE_URL = (os.getenv("HERMES_CHEAP_BASE_URL", "").strip()
                  or _LOCAL_ENDPOINTS.get(CHEAP_PROVIDER, ""))

SUPERVISOR_MODEL = os.getenv("HERMES_SUPERVISOR_MODEL", "").strip()
SUPERVISOR_PROVIDER = os.getenv("HERMES_SUPERVISOR_PROVIDER", "").strip()
SUPERVISOR_BASE_URL = (os.getenv("HERMES_SUPERVISOR_BASE_URL", "").strip()
                       or _LOCAL_ENDPOINTS.get(SUPERVISOR_PROVIDER, ""))


def _endpoint(kind: str):
    if kind == "cheap":
        return CHEAP_PROVIDER, CHEAP_BASE_URL, CHEAP_MODEL
    if kind == "supervisor":
        return SUPERVISOR_PROVIDER, SUPERVISOR_BASE_URL, SUPERVISOR_MODEL
    if kind == "worker":
        return WORKER_PROVIDER, WORKER_BASE_URL, WORKER_MODEL
    return "", "", ""


def supervisor_split() -> bool:
    if MODE != "per_user" or not SUPERVISOR_PROVIDER:
        return False
    return ((SUPERVISOR_PROVIDER, SUPERVISOR_BASE_URL)
            != (WORKER_PROVIDER, WORKER_BASE_URL))


def cheap_available() -> bool:
    return MODE == "per_user" and bool(CHEAP_MODEL)

_lock = threading.Lock()
_known: Optional[Set[str]] = None
_provisioned: Set[str] = set()
_failures: Dict[str, str] = {}
_create_locks: Dict[str, threading.Lock] = {}
_warming: Set[str] = set()


def _bin() -> str:
    return os.getenv("HERMES_CLI_BIN", "hermes")


def profile_id(username: str, *, worker: bool = False, cheap: bool = False,
               supervisor: bool = False) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", (username or "").lower()).strip("-")
    digest = hashlib.sha256((username or "").encode("utf-8")).hexdigest()[:6]
    if supervisor:
        suffix = "-s"
    else:
        suffix = ("-wc" if cheap else "-w") if worker else ""
    room = 64 - len(PREFIX) - 1 - 1 - len(digest) - len(suffix)
    slug = (slug[:room] or "user").strip("-") or "user"
    pid = f"{PREFIX}-{slug}-{digest}{suffix}"
    if not PROFILE_ID_RE.match(pid):
        pid = f"{PREFIX}-user-{digest}{suffix}"
    return pid


def _run(args: List[str], timeout: int = 180) -> subprocess.CompletedProcess:
    return subprocess.run([_bin()] + args, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=timeout)


def list_profiles(refresh: bool = False) -> Set[str]:
    global _known
    with _lock:
        if _known is not None and not refresh:
            return set(_known)
    names: Set[str] = set()
    if shutil.which(_bin()):
        try:
            p = _run(["profile", "list"], timeout=60)
            for line in (p.stdout or "").splitlines():
                for tok in re.findall(r"[a-z0-9][a-z0-9_-]{2,63}", line):
                    if tok.startswith(PREFIX + "-") or tok == "default":
                        names.add(tok)
        except Exception:
            pass
    with _lock:
        _known = names
    return set(names)


def _configure_endpoint(pid: str, provider: str, base_url: str,
                        model: str) -> bool:
    settings = [("model.provider", provider),
                *([("model.base_url", base_url)] if base_url else []),
                ("model.default", model),
                ("memory.provider", "")]
    for key, value in settings:
        try:
            p = _run(["-p", pid, "config", "set", key, value], timeout=60)
        except Exception as e:
            with _lock:
                _failures[pid] = f"config set {key}: {e}"
            return False
        if p.returncode != 0:
            with _lock:
                _failures[pid] = (f"config set {key} failed: "
                                  f"{(p.stderr or p.stdout or '').strip()[:200]}")
            return False
    return True


_endpoint_done: Set[str] = set()


def _ensure_worker_endpoint(pid: Optional[str], worker: bool,
                            cheap: bool, supervisor: bool = False) -> None:
    if not pid:
        return
    kind = "supervisor" if supervisor else "" if cheap else "worker" if worker else ""
    if not kind:
        return
    provider, base_url, model = _endpoint(kind)
    if not base_url:
        return
    with _lock:
        if pid in _endpoint_done:
            return
        _endpoint_done.add(pid)
    if not _configure_endpoint(pid, provider, base_url, model):
        with _lock:
            _endpoint_done.discard(pid)


def ensure(username: str, *, worker: bool = False, cheap: bool = False,
           supervisor: bool = False) -> Optional[str]:
    pid = _ensure(username, worker=worker, cheap=cheap, supervisor=supervisor)
    _ensure_worker_endpoint(pid, worker, cheap, supervisor)
    return pid


def _ensure(username: str, *, worker: bool = False, cheap: bool = False,
            supervisor: bool = False) -> Optional[str]:
    if MODE != "per_user" or not username:
        return None
    if cheap and not cheap_available():
        cheap = False
    if supervisor and not supervisor_split():
        supervisor = False
        worker = True
    pid = profile_id(username, worker=worker, cheap=cheap,
                     supervisor=supervisor)

    with _lock:
        if pid in _provisioned:
            return pid
        if pid in _failures:
            return None

    with _lock:
        gate = _create_locks.setdefault(pid, threading.Lock())
    with gate:
        return _create(pid, username, worker=worker, cheap=cheap,
                       supervisor=supervisor)


def _create(pid: str, username: str, *, worker: bool, cheap: bool,
            supervisor: bool) -> Optional[str]:
    with _lock:
        if pid in _provisioned:
            return pid
        if pid in _failures:
            return None
    if pid in list_profiles():
        with _lock:
            _provisioned.add(pid)
        return pid

    args = ["profile", "create", pid, "--no-alias",
            "--description",
            (f"AgentForge supervisor runs for '{username}' on "
             f"{SUPERVISOR_PROVIDER}/{SUPERVISOR_MODEL}. Delegates, calls no tools."
             if supervisor else
             f"AgentForge cheap-tier workers for '{username}' on "
             f"{CHEAP_PROVIDER}/{CHEAP_MODEL}. Mechanical steps only."
             if cheap else
             f"AgentForge worker runs for user '{username}'. Isolated: runs sub-agents, "
             "holds no personal memory." if worker else
             f"AgentForge workspace for user '{username}'. Holds that account's agents, "
             "memory and sessions.")]
    if CLONE_FROM:
        args += ["--clone-from", CLONE_FROM]
    try:
        p = _run(args)
    except Exception as e:
        with _lock:
            _failures[pid] = str(e)
        return None

    if p.returncode != 0:
        err = (p.stderr or p.stdout or "").strip()[:300]
        if "exists" in err.lower():
            with _lock:
                _provisioned.add(pid)
            return pid
        with _lock:
            _failures[pid] = err
        return None

    kind = "supervisor" if supervisor else "cheap" if cheap else ""
    if kind and not _configure_endpoint(pid, *_endpoint(kind)):
        return None
    with _lock:
        _provisioned.add(pid)
        if _known is not None:
            _known.add(pid)
    return pid


def warm(username: str) -> bool:
    """Create this user's profiles in the background so the first message
    does not pay for `hermes profile create` (about 12 s measured).

    Returns True when a background job was started. Safe to call on every
    page load: it does nothing once the profiles exist.
    """
    if MODE != "per_user" or not username:
        return False
    with _lock:
        if username in _warming:
            return False
        _warming.add(username)

    def go() -> None:
        try:
            for_role(username, "interview")
            for_role(username, "supervisor")
            for_role(username, "worker")
        except Exception:
            pass
        finally:
            with _lock:
                _warming.discard(username)

    threading.Thread(target=go, name="warm-profiles", daemon=True).start()
    return True


def is_warm(username: str) -> bool:
    if MODE != "per_user" or not username:
        return True
    with _lock:
        return profile_id(username) in _provisioned


def for_role(username: str, role: str, tier: str = "") -> Optional[str]:
    if role == "supervisor":
        if supervisor_split():
            got = ensure(username, supervisor=True)
            if got:
                return got
        role = "worker"
    if role == "worker" and WORKER_SUBPROFILE:
        if tier == "cheap" and cheap_available():
            got = ensure(username, worker=True, cheap=True)
            if got:
                return got
        return ensure(username, worker=True) or ensure(username)
    return ensure(username)


def status(username: str = "") -> Dict[str, object]:
    out: Dict[str, object] = {
        "mode": MODE,
        "prefix": PREFIX,
        "clone_from": CLONE_FROM or None,
        "worker_subprofile": WORKER_SUBPROFILE,
        "failures": dict(_failures),
    }
    if username and MODE == "per_user":
        out["profile"] = profile_id(username)
        out["worker_profile"] = (profile_id(username, worker=True)
                                 if WORKER_SUBPROFILE else out["profile"])
        out["provisioned"] = out["profile"] in _provisioned
    out["supervisor_tier"] = (
        {"enabled": True, "model": SUPERVISOR_MODEL,
         "provider": SUPERVISOR_PROVIDER, "base_url": SUPERVISOR_BASE_URL,
         "profile": profile_id(username, supervisor=True) if username else None}
        if supervisor_split() else
        {"enabled": False, "shares": "worker profile"})
    out["cheap_tier"] = (
        {"enabled": True, "model": CHEAP_MODEL, "provider": CHEAP_PROVIDER,
         "base_url": CHEAP_BASE_URL,
         "profile": profile_id(username, worker=True, cheap=True) if username else None}
        if cheap_available() else {"enabled": False})
    return out
