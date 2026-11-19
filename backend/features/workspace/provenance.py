"""Which workspace files did the agents write, and which did the person?

A workspace accumulates. The files a run produces are still there when the
next run starts, indistinguishable from the ones the person dropped in, and
they are read as inputs. That is usually what you want -- last month's report
is a legitimate input to this month's.

It stops being what you want when the earlier file was wrong. On 18 Nov a
worker fabricated policy_rules.md -- invented exchange rates, a rule citing a
section that does not exist -- and it sat in the workspace afterwards. The
next run read it as policy. Three agents refused it on the content, which is
the system working, but nothing in the system knew the file was a previous
run's output rather than the person's document.

Worse, grounding takes its sources from whatever is already in the workspace.
An invented file could be used to ground the next invented file, so a
fabrication could certify its own successor. Provenance closes that: a file
produced by an earlier run is not evidence of anything.

The record lives in the team directory, not the workspace, so it never shows
up in the person's file list and cannot be read or written by an agent.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Iterable, Optional, Set

_FILE = "produced.json"
_SUPPLIED = "supplied.json"


def _path(team_dir: str, name: str = _FILE) -> Path:
    return Path(team_dir) / name


def _read(team_dir: str, name: str) -> Set[str]:
    try:
        raw = _path(team_dir, name).read_text(encoding="utf-8")
        data = json.loads(raw)
    except Exception:
        # Best effort by design: a missing, unreadable or malformed record
        # must never fail a run. Falling back to "nothing is known" only
        # makes the check weaker, never wrong.
        return set()
    names = data.get("files") if isinstance(data, dict) else None
    return {str(n) for n in names} if isinstance(names, list) else set()


def known(team_dir: str) -> Set[str]:
    """Names this team's agents have produced in any previous run."""
    return _read(team_dir, _FILE)


def supplied(team_dir: str) -> Set[str]:
    """Names the person put into this workspace themselves."""
    return _read(team_dir, _SUPPLIED)


def record(team_dir: str, names: Iterable[str],
           name: str = _FILE) -> None:
    """Add names to a record. Best effort: never fails a run."""
    names = {str(n) for n in names if n}
    if not names:
        return
    merged = sorted(_read(team_dir, name) | names)
    try:
        _path(team_dir, name).parent.mkdir(parents=True, exist_ok=True)
        _path(team_dir, name).write_text(
            json.dumps({"files": merged}, indent=1), encoding="utf-8")
    except Exception:
        pass


def _basename(name: str) -> str:
    """Last path segment, whichever separator the caller used.

    Path(...).name only splits backslashes on Windows, and these records are
    written by a server that may run on either -- a record of
    "C:\\x\\y\\extra.csv" matches nothing when the workspace lists
    "extra.csv".
    """
    return str(name).replace("\\", "/").rstrip("/").rsplit("/", 1)[-1]


# The callers hand back different shapes: the upload route returns a list of
# dicts ({"name": ..., "bytes": ...}), adoption returns a list of path
# strings. Stringifying a dict produced a junk "name", which filled the
# supplied record with garbage -- and because the record was then non-empty,
# every real upload was classified as output and excluded from grounding.
# One wrong assumption about a return type, two false accusations.
_NAME_KEYS = ("name", "path", "filename", "file", "rel")


def _rel(entry) -> str:
    """The path an entry names, relative and slash-separated."""
    raw = _as_path(entry)
    return raw.replace("\\", "/").strip("/") if raw else ""


def _as_path(entry) -> str:
    if isinstance(entry, dict):
        for k in _NAME_KEYS:
            v = entry.get(k)
            if isinstance(v, str) and v.strip():
                return v
        return ""
    if isinstance(entry, (str, Path)):
        return str(entry)
    return ""


def record_supplied(team_dir: str, names: Iterable) -> None:
    """Note files the person uploaded. Called when they enter the workspace.

    Accepts whatever the upload paths actually return. An entry it cannot
    read a name from is skipped rather than recorded as nonsense: a junk
    entry would make the record non-empty and turn every genuine file into
    a suspect.

    Both the full relative path and the bare name are recorded, because the
    callers and the workspace listing do not agree: a folder drop is adopted
    as "pics/shot.png" and listed as "pics/shot.png", while an upload
    reports only "shot.png". Recording one spelling left every file in a
    subfolder permanently unmatched, and therefore permanently suspect.
    """
    out = []
    for e in names:
        rel = _rel(e)
        if not rel:
            continue
        out.append(rel)
        base = _basename(rel)
        if base and base != rel:
            out.append(base)
    record(team_dir, out, _SUPPLIED)


def derived(team_dir: str, present: Iterable[str],
            this_run: Optional[Set[str]] = None) -> list:
    """Workspace files that no human put there, from earlier runs.

    Two records, and which one is authoritative matters. Listing what the
    AGENTS produced only knows about files written since that record began:
    a workspace that already held a fabricated rollup carried on trusting it,
    because nothing had recorded it. Listing what the PERSON supplied
    inverts the default -- anything else is output, including files that
    predate the record.

    A team with no supplied record yet (built before this existed) falls
    back to the produced record, so nothing suddenly treats a real upload as
    suspect.
    """
    from . import jail
    this_run = this_run or set()
    present = [n for n in present if not jail.is_machinery(n)]
    mine = supplied(team_dir)

    def seen(n: str, where) -> bool:
        # the listing may give "pics/shot.png" where the record holds
        # "shot.png", or the other way round
        return n in where or _basename(n) in where

    if mine:
        return [n for n in present
                if not seen(n, mine) and not seen(n, this_run)]
    made = known(team_dir)
    return [n for n in present if seen(n, made) and not seen(n, this_run)]


def sources(ws_dir: str, present: Iterable[str], stale_names: Iterable[str],
            this_run: Set[str]) -> list:
    """The files an agent may be grounded against.

    Everything in the workspace except the leftovers of earlier runs. A file
    this run produced stays in: it was checked when it was written, and the
    chain from one agent to the next is how a team is supposed to work.
    """
    from . import jail
    root = Path(ws_dir)
    skip = set(stale_names)
    # An agent's own memory is not evidence about the user's data.
    return [root / n for n in present
            if not jail.is_machinery(n) and (n not in skip or n in this_run)]



