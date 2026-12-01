"""Remembers which workspace files the team produced and which the user supplied."""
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
        return set()
    names = data.get("files") if isinstance(data, dict) else None
    return {str(n) for n in names} if isinstance(names, list) else set()


def known(team_dir: str) -> Set[str]:
    return _read(team_dir, _FILE)


def supplied(team_dir: str) -> Set[str]:
    return _read(team_dir, _SUPPLIED)


def record(team_dir: str, names: Iterable[str],
           name: str = _FILE) -> None:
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
    return str(name).replace("\\", "/").rstrip("/").rsplit("/", 1)[-1]


_NAME_KEYS = ("name", "path", "filename", "file", "rel")


def _rel(entry) -> str:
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
    from . import jail
    this_run = this_run or set()
    present = [n for n in present if not jail.is_machinery(n)]
    mine = supplied(team_dir)

    def seen(n: str, where) -> bool:
        return n in where or _basename(n) in where

    if mine:
        return [n for n in present
                if not seen(n, mine) and not seen(n, this_run)]
    made = known(team_dir)
    return [n for n in present if seen(n, made) and not seen(n, this_run)]


def sources(ws_dir: str, present: Iterable[str], stale_names: Iterable[str],
            this_run: Set[str]) -> list:
    from . import jail
    root = Path(ws_dir)
    skip = set(stale_names)
    return [root / n for n in present
            if not jail.is_machinery(n) and (n not in skip or n in this_run)]
