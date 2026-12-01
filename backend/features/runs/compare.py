"""Side-by-side comparison of two runs.

Answers "what changed?" after a replay with an edited request or a different
saved version of the team: what each run cost and how long it took, which
agents did how much, which instructions only one of them sent out, and a
line-by-line difference between the two final answers.
"""
from __future__ import annotations

import difflib
from collections import Counter
from typing import Any, Dict, List

from . import repository

MAX_DIFF_CHARS = 20000
MAX_DIFF_LINES = 400
_ACTIVITY = ("delegate", "tool", "agent_result", "error", "blocked",
             "approval_requested", "memory_saved")

def _meta(run: Dict[str, Any]) -> Dict[str, Any]:
    end = run.get("finished") or run.get("created") or 0
    return {
        "id": run["id"],
        "message": run.get("message") or "",
        "status": run.get("status") or "",
        "duration_s": max(0, round(end - (run.get("created") or end))),
        "agent_calls": run.get("agent_calls") or 0,
        "tokens": (run.get("input_tokens") or 0) + (run.get("output_tokens") or 0),
        "cost_usd": round(run.get("estimated_cost_usd") or 0, 4),
        "spec_version": run.get("spec_version"),
        "replay_of": run.get("replay_of") or "",
        "created": run.get("created"),
    }

def _diff(a: str, b: str) -> List[Dict[str, str]]:
    a_lines = (a or "")[:MAX_DIFF_CHARS].splitlines()
    b_lines = (b or "")[:MAX_DIFF_CHARS].splitlines()
    # Line-level opcodes stay fast on long answers; ndiff compares similar
    # lines pairwise and takes minutes on two 10,000-line texts.
    matcher = difflib.SequenceMatcher(None, a_lines, b_lines, autojunk=False)
    out: List[Dict[str, str]] = []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            out.extend({"op": " ", "text": t} for t in a_lines[i1:i2])
        else:
            out.extend({"op": "-", "text": t} for t in a_lines[i1:i2])
            out.extend({"op": "+", "text": t} for t in b_lines[j1:j2])
        if len(out) >= MAX_DIFF_LINES:
            break
    return out[:MAX_DIFF_LINES]

def _activity(trace: List[Dict[str, Any]]) -> Counter:
    return Counter((t["agent"], t["kind"]) for t in trace
                   if t["kind"] in _ACTIVITY)

def _instructions(trace: List[Dict[str, Any]]) -> List[str]:
    return [f"{t['agent']} → {(t['detail'] or '')[:200]}"
            for t in trace if t["kind"] == "delegate"]

def compare(a_id: str, b_id: str) -> Dict[str, Any]:
    a, b = repository.get_run(a_id), repository.get_run(b_id)
    ta, tb = repository.get_trace(a_id), repository.get_trace(b_id)
    ca, cb = _activity(ta), _activity(tb)
    rows = [{"agent": k[0], "kind": k[1], "a": ca.get(k, 0), "b": cb.get(k, 0)}
            for k in sorted(set(ca) | set(cb))]
    ia, ib = _instructions(ta), _instructions(tb)
    answer_a, answer_b = a.get("answer") or "", b.get("answer") or ""
    ratio = difflib.SequenceMatcher(
        None, answer_a[:MAX_DIFF_CHARS], answer_b[:MAX_DIFF_CHARS]).ratio() \
        if (answer_a or answer_b) else 1.0
    return {
        "a": _meta(a), "b": _meta(b),
        "activity": rows,
        "only_in_a": [x for x in ia if x not in ib],
        "only_in_b": [x for x in ib if x not in ia],
        "answer_similarity": round(ratio, 3),
        "answer_diff": _diff(answer_a, answer_b),
        "same_answer": answer_a.strip() == answer_b.strip(),
    }
