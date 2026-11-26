"""Pick a model for each agent by what it needs and what it costs.

A team has a policy:

* ``manual``   -- today's behaviour: each agent uses the model it was given,
                  or the server default.
* ``cheapest`` -- the cheapest available model that is good enough.
* ``balanced`` -- the cheapest model with one step of headroom over what the
                  agent needs.
* ``best``     -- the best available model (cheapest among equals).

"Good enough" is a quality score worked out from the agent: a mechanical
agent needs less than one that reasons hard or runs code or a browser. An
agent that was given a model by name always keeps it.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

from . import catalogue

POLICIES = ("manual", "cheapest", "balanced", "best")
HEAVY_TOOLSETS = {"browser", "code_execution", "terminal", "computer"}
HARD_REASONING = {"high", "xhigh", "max", "ultra"}
# A rough size for one model call, to put a price on a choice.
CALL_IN_TOKENS, CALL_OUT_TOKENS = 4000, 1000
EXPECTED_CALLS = 3


def need(agent: Any, supervisor: bool = False) -> int:
    n = 2 if getattr(agent, "model_tier", "capable") == "cheap" else 3
    if getattr(agent, "reasoning", "") in HARD_REASONING:
        n += 1
    if HEAVY_TOOLSETS & set(getattr(agent, "toolsets", None) or []):
        n += 1
    if supervisor:
        n = max(n, 4)
    return max(1, min(5, n))


def call_cost(entry: Dict[str, Any], fallback_price: Tuple[float, float]) -> float:
    pi = entry.get("price_in")
    po = entry.get("price_out")
    pi = fallback_price[0] if pi is None else pi
    po = fallback_price[1] if po is None else po
    return (pi * CALL_IN_TOKENS + po * CALL_OUT_TOKENS) / 1_000_000


def _median_price(models: List[Dict[str, Any]]) -> Tuple[float, float]:
    priced = sorted((m["price_in"], m["price_out"]) for m in models
                    if m.get("price_in") is not None and m.get("price_out") is not None)
    return priced[len(priced) // 2] if priced else (3.0, 15.0)


def choose(policy: str, want: int,
           models: Optional[List[Dict[str, Any]]] = None
           ) -> Tuple[Optional[Dict[str, Any]], str]:
    models = catalogue.enabled() if models is None else models
    if not models:
        return None, "no model is switched on in the catalogue"
    med = _median_price(models)
    cost = lambda m: call_cost(m, med)  # noqa: E731
    target = want + 1 if policy == "balanced" else want
    good = [m for m in models if m["quality"] >= target]
    if policy == "balanced" and not good:
        good = [m for m in models if m["quality"] >= want]
    if policy == "best":
        top = max(m["quality"] for m in models)
        pick = min((m for m in models if m["quality"] == top), key=cost)
        return pick, f"best available (quality {top})"
    if not good:
        top = max(m["quality"] for m in models)
        pick = min((m for m in models if m["quality"] == top), key=cost)
        return pick, (f"nothing available reaches quality {want}; "
                      f"using the best there is ({top})")
    pick = min(good, key=lambda m: (cost(m), -m["quality"]))
    return pick, (f"cheapest with quality {pick['quality']} or more "
                  f"(needs {want})")


def _entry_for(agent: Any) -> Optional[Dict[str, Any]]:
    return catalogue.find(agent.model, agent.provider) if agent.model else None


def for_agent(policy: str, agent: Any, supervisor: bool = False) -> Dict[str, str]:
    """{'model':..., 'provider':...} to pass to the runtime; {} to leave it
    to the server default."""
    if getattr(agent, "model", ""):
        return {"model": agent.model, "provider": getattr(agent, "provider", "")}
    if policy not in POLICIES or policy == "manual":
        return {}
    pick, _why = choose(policy, need(agent, supervisor))
    if not pick:
        return {}
    return {"model": pick["model"], "provider": pick["provider"]}


def plan(spec: Any) -> Dict[str, Any]:
    """What each agent would run on, why, and a rough price for one run."""
    policy = getattr(spec.main_agent, "model_policy", "manual")
    models = catalogue.enabled()
    med = _median_price(models) if models else (3.0, 15.0)
    rows: List[Dict[str, Any]] = []
    agents = [(spec.main_agent, True)] + [(a, False) for a in spec.sub_agents
                                          if getattr(a, "active", True)]
    total = 0.0
    for a, sup in agents:
        want = need(a, sup)
        entry: Optional[Dict[str, Any]] = None
        if getattr(a, "model", ""):
            entry = _entry_for(a)
            why = "set on the agent"
            provider, model = a.provider, a.model
        elif policy == "manual":
            why = "server default"
            provider = model = ""
        else:
            entry, why = choose(policy, want, models)
            provider = entry["provider"] if entry else ""
            model = entry["model"] if entry else ""
        price = call_cost(entry, med) * EXPECTED_CALLS if entry else None
        if price is not None:
            total += price
        rows.append({
            "agent": a.name, "supervisor": sup, "needs": want,
            "provider": provider, "model": model, "why": why,
            "quality": entry["quality"] if entry else None,
            "est_run_cost": round(price, 4) if price is not None else None,
            "estimated_price": bool(entry and (entry.get("estimated")
                                    or entry.get("price_in") is None)),
        })
    return {"policy": policy, "agents": rows,
            "est_run_cost": round(total, 4),
            "note": "A rough guide: about 3 calls per agent of ~4,000 tokens "
                    "in and ~1,000 out. Real cost depends on the work."}


def default_fallbacks(policy: str, spec: Any) -> List[str]:
    """When a team has no fallbacks of its own and a policy is on, other
    available models, best first, as 'provider/model'."""
    if policy == "manual":
        return []
    ms = sorted(catalogue.enabled(), key=lambda m: -m["quality"])
    return [f"{m['provider']}/{m['model']}" if m["provider"] else m["model"]
            for m in ms][:3]
