"""Pass criteria for a team test, written one per line.

A line is either a plain check we can decide ourselves, or a sentence a
model grades:

    contains: refund policy         the answer includes this text
    not contains: lorem ipsum       the answer must not include it
    regex: \\d{4}-\\d{2}-\\d{2}        the answer matches this pattern
    file: report.md                 the run produced a file with this name
    max cost: 0.05                  total cost in US dollars stays under
    max seconds: 120                the run finishes within this time
    Gives a clear recommendation    anything else: graded by a model

Plain checks never need a model, so they are free and repeatable; the judge
is only used for what cannot be checked by looking.
"""
from __future__ import annotations

import re
from typing import Any, Callable, Dict, List, Optional, Tuple

MAX_LINES = 12
MAX_LINE = 400

_PREFIXES = ("not contains", "contains", "regex", "file", "max cost",
             "max seconds")


def parse(line: str) -> Dict[str, str]:
    """Turn one line into {"kind", "arg", "raw"}. Raises ValueError with a
    message fit to show the person if the line can't be used."""
    raw = (line or "").strip()
    if not raw:
        raise ValueError("A criterion can't be empty.")
    if len(raw) > MAX_LINE:
        raise ValueError(f"A criterion can be at most {MAX_LINE} characters.")
    low = raw.lower()
    for p in _PREFIXES:
        if low.startswith(p + ":"):
            arg = raw[len(p) + 1:].strip()
            if not arg:
                raise ValueError(f'"{p}:" needs something after it.')
            if p == "regex":
                try:
                    re.compile(arg)
                except re.error as e:
                    raise ValueError(f"That pattern isn't valid: {e}")
            if p in ("max cost", "max seconds"):
                try:
                    if float(arg.lstrip("$")) <= 0:
                        raise ValueError
                except ValueError:
                    raise ValueError(f'"{p}:" needs a positive number.')
            return {"kind": p, "arg": arg, "raw": raw}
    return {"kind": "judge", "arg": raw, "raw": raw}


def parse_all(lines: List[str]) -> List[Dict[str, str]]:
    cleaned = [l for l in (lines or []) if (l or "").strip()]
    if not cleaned:
        raise ValueError("Add at least one thing the answer must satisfy.")
    if len(cleaned) > MAX_LINES:
        raise ValueError(f"Use at most {MAX_LINES} criteria per test.")
    return [parse(l) for l in cleaned]


def judge_prompt(request: str, answer: str, claim: str) -> List[Dict[str, str]]:
    return [
        {"role": "system", "content": (
            "You grade answers. Decide only whether the ANSWER satisfies the "
            "CRITERION, using nothing but the text of the answer. Do not "
            "give credit for effort, tone or things the criterion does not "
            "ask for, and do not assume facts that are not in the answer.\n"
            "Reply with exactly two lines:\n"
            "VERDICT: PASS or VERDICT: FAIL\n"
            "REASON: one short sentence")},
        {"role": "user", "content": (
            f"REQUEST:\n{request[:2000]}\n\nANSWER:\n{answer[:12000]}\n\n"
            f"CRITERION:\n{claim}")},
    ]


_VERDICT = re.compile(r"VERDICT\s*:\s*(PASS|FAIL)", re.I)
_REASON = re.compile(r"REASON\s*:\s*(.+)", re.I)


def read_verdict(reply: str) -> Tuple[bool, str]:
    """An unclear grader reply counts as a fail: a test that can't tell
    whether it passed has not passed."""
    m = _VERDICT.search(reply or "")
    if not m:
        return False, "the grader gave no clear verdict"
    why = _REASON.search(reply)
    return m.group(1).upper() == "PASS", (why.group(1).strip()[:300] if why else "")


def evaluate(crit: Dict[str, str], run: Dict[str, Any], request: str,
             answer: str, produced: str,
             judge: Optional[Callable[[str, str, str], Tuple[bool, str]]]
             ) -> Tuple[bool, str]:
    kind, arg = crit["kind"], crit["arg"]
    if kind == "contains":
        ok = arg.lower() in answer.lower()
        return ok, "found" if ok else "not in the answer"
    if kind == "not contains":
        ok = arg.lower() not in answer.lower()
        return ok, "absent" if ok else "it is in the answer"
    if kind == "regex":
        ok = re.search(arg, answer, re.S) is not None
        return ok, "matched" if ok else "no match"
    if kind == "file":
        ok = arg.lower() in produced.lower()
        return ok, "produced" if ok else "no such file was produced"
    if kind == "max seconds":
        start, end = run.get("created"), run.get("finished")
        if not (start and end):
            return False, "the run's time was not recorded"
        took = float(end) - float(start)
        return took <= float(arg), f"took {took:.0f}s"
    if kind == "max cost":
        cost = run.get("estimated_cost_usd")
        if not cost:
            return False, "no cost was reported for this run"
        return float(cost) <= float(arg.lstrip("$")), f"cost ${float(cost):.4f}"
    if judge is None:
        return False, "no grader is available"
    return judge(request, answer, arg)
