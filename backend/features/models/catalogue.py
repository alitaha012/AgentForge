"""The models a team may be given, with what they cost and how good they are.

Each entry has a provider, a model name, a price per million tokens, and a
quality score from 1 (simple, mechanical work) to 5 (hard reasoning).

The built-in list is a starting point, not a price list to trust blindly:
prices change and quality is a judgement. Entries marked `estimated` carry
a price that was not confirmed against the provider's current price page.
An admin can correct any entry, add models, or switch models on and off
(stored in the database over the built-ins).

A model is *available* to the router when an admin switched it on, or when
it is one the server is already configured to use (HERMES_*_MODEL in the
environment). Nothing else is ever picked, so the router cannot choose a
model nobody set up credentials for.
"""
from __future__ import annotations

import os
from typing import Any, Dict, List, Optional

from ...core.db import DB, LOCK

DEFAULTS: List[Dict[str, Any]] = [
    {"provider": "anthropic", "model": "claude-haiku-4-5", "label": "Claude Haiku 4.5",
     "price_in": 1.0, "price_out": 5.0, "quality": 3, "estimated": True},
    {"provider": "anthropic", "model": "claude-sonnet-4-5", "label": "Claude Sonnet 4.5",
     "price_in": 3.0, "price_out": 15.0, "quality": 4, "estimated": False},
    {"provider": "anthropic", "model": "claude-sonnet-4-6", "label": "Claude Sonnet 4.6",
     "price_in": 3.0, "price_out": 15.0, "quality": 4, "estimated": True},
    {"provider": "anthropic", "model": "claude-sonnet-5", "label": "Claude Sonnet 5",
     "price_in": 2.0, "price_out": 10.0, "quality": 5, "estimated": False},
    {"provider": "ollama", "model": "qwen2.5:7b", "label": "Qwen 2.5 7B (local)",
     "price_in": 0.0, "price_out": 0.0, "quality": 1, "estimated": False},
    {"provider": "ollama", "model": "qwen2.5:14b", "label": "Qwen 2.5 14B (local)",
     "price_in": 0.0, "price_out": 0.0, "quality": 2, "estimated": False},
]

ENV_MODELS = ("HERMES_MODEL", "HERMES_INTERVIEW_MODEL", "HERMES_WORKER_MODEL",
              "HERMES_SUPERVISOR_MODEL", "HERMES_CHEAP_MODEL")


def _env_provider(var: str) -> str:
    stem = var[:-len("_MODEL")]
    return os.getenv(stem + "_PROVIDER", "").strip()


def configured() -> List[tuple]:
    """(provider, model) pairs the server's environment already uses."""
    out = []
    for var in ENV_MODELS:
        m = os.getenv(var, "").strip()
        if m:
            p = _env_provider(var) or ("ollama" if var == "HERMES_CHEAP_MODEL" else "")
            if (p, m) not in out:
                out.append((p, m))
    return out


def _overrides() -> Dict[tuple, Dict[str, Any]]:
    rows = DB.execute("SELECT * FROM model_catalogue").fetchall()
    return {(r["provider"], r["model"]): dict(r) for r in rows}


def entries() -> List[Dict[str, Any]]:
    """Every known model: built-ins, then admin changes and additions on top,
    each with `enabled` worked out."""
    over = _overrides()
    conf = {m for _p, m in configured()}
    seen: Dict[tuple, Dict[str, Any]] = {}
    for d in DEFAULTS:
        seen[(d["provider"], d["model"])] = dict(d, builtin=True)
    for key, o in over.items():
        base = seen.get(key) or {"provider": key[0], "model": key[1],
                                 "label": key[1], "price_in": None,
                                 "price_out": None, "quality": 3,
                                 "estimated": True, "builtin": False}
        for f in ("label", "price_in", "price_out", "quality"):
            if o.get(f) is not None and o.get(f) != "":
                base[f] = o[f]
        if o.get("price_in") is not None or o.get("price_out") is not None:
            base["estimated"] = False
        base["admin_enabled"] = o.get("enabled")
        seen[key] = base
    out = []
    for e in seen.values():
        flag = e.get("admin_enabled")
        e["in_environment"] = e["model"] in conf
        e["enabled"] = bool(flag) if flag is not None else e["in_environment"]
        out.append(e)
    # A model the server is configured for but the list has never heard of
    # still deserves a place, with unknown price.
    known = {(e["provider"], e["model"]) for e in out}
    for p, m in configured():
        if (p, m) not in known and not any(e["model"] == m for e in out):
            out.append({"provider": p, "model": m, "label": m, "price_in": None,
                        "price_out": None, "quality": 3, "estimated": True,
                        "builtin": False, "in_environment": True,
                        "admin_enabled": None, "enabled": True})
    out.sort(key=lambda e: (-int(e["enabled"]), e["quality"], e["model"]))
    return out


def enabled() -> List[Dict[str, Any]]:
    return [e for e in entries() if e["enabled"]]


def find(model: str, provider: str = "") -> Optional[Dict[str, Any]]:
    for e in entries():
        if e["model"] == model and (not provider or e["provider"] == provider):
            return e
    return None


def save(provider: str, model: str, **fields: Any) -> Dict[str, Any]:
    """Change or add one entry. Only the given fields change."""
    cur = DB.execute("SELECT * FROM model_catalogue WHERE provider=? AND model=?",
                     (provider, model)).fetchone()
    row = dict(cur) if cur else {"provider": provider, "model": model,
                                 "label": None, "price_in": None,
                                 "price_out": None, "quality": None,
                                 "enabled": None}
    for k, v in fields.items():
        if k in row and k not in ("provider", "model"):
            row[k] = v
    with LOCK:
        DB.execute(
            "INSERT INTO model_catalogue(provider,model,label,price_in,price_out,"
            "quality,enabled) VALUES(?,?,?,?,?,?,?) ON CONFLICT(provider,model) "
            "DO UPDATE SET label=excluded.label, price_in=excluded.price_in,"
            " price_out=excluded.price_out, quality=excluded.quality,"
            " enabled=excluded.enabled",
            (provider, model, row["label"], row["price_in"], row["price_out"],
             row["quality"], row["enabled"]))
        DB.commit()
    return find(model, provider) or {}


def reset(provider: str, model: str) -> bool:
    with LOCK:
        cur = DB.execute("DELETE FROM model_catalogue WHERE provider=? AND model=?",
                         (provider, model))
        DB.commit()
    return bool(cur.rowcount)
