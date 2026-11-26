from __future__ import annotations

import json
import os
import threading
import urllib.parse
import urllib.request
from collections import OrderedDict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, List, Set

from ...config import int_env


@dataclass
class Tool:
    name: str
    description: str
    requires: List[str] = field(default_factory=list)
    run: Callable[..., str] | None = None


def _web_search(query: str, run_id: str = "") -> str:
    searx = os.getenv("SEARX_BASE_URL")
    if searx:
        url = searx.rstrip("/") + "/search?" + urllib.parse.urlencode(
            {"q": query, "format": "json"}
        )
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(url, timeout=20) as r:
            data = json.loads(r.read())
        out = [f"- {o.get('title')}: {(o.get('content') or '')[:200]} ({o.get('url')})"
               for o in data.get("results", [])[:5]]
        return "\n".join(out) or "no results"

    key = os.getenv("SERPER_API_KEY")
    if not key:
        return ("[web_search unavailable: set SEARX_BASE_URL for a local search "
                "instance, or SERPER_API_KEY for the cloud one]")
    req = urllib.request.Request(
        "https://google.serper.dev/search",
        data=json.dumps({"q": query}).encode(),
        headers={"X-API-KEY": key, "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=20) as r:
        data = json.loads(r.read())
    out = [f"- {o.get('title')}: {o.get('snippet')} ({o.get('link')})"
           for o in data.get("organic", [])[:5]]
    return "\n".join(out) or "no results"


def _fetch_url(url: str, run_id: str = "") -> str:
    if not url.startswith(("http://", "https://")):
        return "[fetch_url: need an http(s) url]"
    req = urllib.request.Request(url, headers={"User-Agent": "agentforge/0.1"})
    with urllib.request.urlopen(req, timeout=20) as r:
        body = r.read(200_000).decode("utf-8", "replace")
    import re
    body = re.sub(r"<script.*?</script>|<style.*?</style>", " ", body, flags=re.S | re.I)
    body = re.sub(r"<[^>]+>", " ", body)
    return re.sub(r"\s+", " ", body)[:8000]


def _calculator(expr: str, run_id: str = "") -> str:
    import ast
    import operator as op
    ops = {ast.Add: op.add, ast.Sub: op.sub, ast.Mult: op.mul, ast.Div: op.truediv,
           ast.Pow: op.pow, ast.USub: op.neg, ast.Mod: op.mod}

    def ev(n):
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)):
            return n.value
        if isinstance(n, ast.BinOp):
            return ops[type(n.op)](ev(n.left), ev(n.right))
        if isinstance(n, ast.UnaryOp):
            return ops[type(n.op)](ev(n.operand))
        raise ValueError("unsupported expression")
    try:
        return str(ev(ast.parse(expr, mode="eval").body))
    except Exception as e:
        return f"[calculator error: {e}]"


# Notes are scoped per run_id, not global -- a single shared dict would mean
# one team's scratch data is readable by every other run, team and user on
# this process, forever (nothing ever evicted it). An OrderedDict doubles as
# a tiny LRU over run_ids: once more runs have saved a note than
# _MAX_NOTE_RUNS, the oldest run's notes are dropped as a backstop, in case
# a run's own cleanup (clear_notes(), called from service.py when a run
# finishes) is ever missed -- a hard crash, say.
_NOTES_LOCK = threading.Lock()
_NOTES: "OrderedDict[str, Dict[str, str]]" = OrderedDict()
_MAX_NOTE_RUNS = int_env("AGENTFORGE_MAX_NOTE_RUNS", 200)
_MAX_NOTES_PER_RUN = int_env("AGENTFORGE_MAX_NOTES_PER_RUN", 200)
_MAX_NOTE_VALUE_CHARS = int_env("AGENTFORGE_MAX_NOTE_VALUE_CHARS", 2000)


def clear_notes(run_id: str) -> None:
    """Free a run's notes as soon as it finishes, rather than leaving them
    for the LRU backstop above to eventually get around to."""
    if not run_id:
        return
    with _NOTES_LOCK:
        _NOTES.pop(run_id, None)


def _save_note(arg: str, run_id: str = "") -> str:
    key, _, val = arg.partition("=")
    key, val = key.strip(), val.strip()[:_MAX_NOTE_VALUE_CHARS]
    with _NOTES_LOCK:
        notes = _NOTES.setdefault(run_id, {})
        _NOTES.move_to_end(run_id)
        while len(_NOTES) > _MAX_NOTE_RUNS:
            _NOTES.popitem(last=False)
        if len(notes) >= _MAX_NOTES_PER_RUN and key not in notes:
            return (f"[save_note: this run already has {_MAX_NOTES_PER_RUN} "
                    "notes -- drop one before adding another]")
        notes[key] = val
    return f"saved note '{key}'"


def _read_notes(_: str, run_id: str = "") -> str:
    with _NOTES_LOCK:
        notes = _NOTES.get(run_id)
        if notes:
            _NOTES.move_to_end(run_id)
        notes = dict(notes) if notes else {}
    return json.dumps(notes, ensure_ascii=False) if notes else "no notes yet"


def _search_knowledge(arg: str, run_id: str = "") -> str:
    # Imported here: the knowledge package reads runs, and runs import this
    # registry, so a top-level import would go round in a circle.
    from ..knowledge import service
    return service.search_tool(arg, run_id)


class ToolRegistry:
    def __init__(self) -> None:
        self._cat: Dict[str, list] | None = None
        self._tools: Dict[str, Tool] = {}
        for t in [
            Tool("web_search", "Search the web for a query, returns top result snippets.",
                 ["SERPER_API_KEY"], _web_search),
            Tool("fetch_url", "Fetch a web page and return its text content.", [], _fetch_url),
            Tool("calculator", "Evaluate an arithmetic expression.", [], _calculator),
            Tool("save_note", "Persist a key=value note for other agents in the team.", [],
                 _save_note),
            Tool("read_notes", "Read all notes saved by the team.", [], _read_notes),
            Tool("search_knowledge",
                 "Search the documents the owner added to this team (its knowledge "
                 "base) for passages that answer a question. Argument: a few "
                 "keywords. Results name their source document; cite it.", [],
                 _search_knowledge),
        ]:
            self._tools[t.name] = t

    def tool_names(self) -> List[str]:
        return list(self._tools)

    def _catalogue(self) -> Dict[str, list]:
        if self._cat is None:
            path = Path(os.getenv(
                "HERMES_CATALOGUE",
                Path(__file__).resolve().parent / "hermes_catalogue.json",
            ))
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                self._cat = {"toolsets": data.get("toolsets") or [],
                             "skills": data.get("skills") or []}
            except Exception:
                self._cat = {"toolsets": [], "skills": []}
        return self._cat

    def toolset_names(self) -> List[str]:
        raw = os.getenv("HERMES_TOOLSETS", "")
        if raw.strip():
            return [t.strip() for t in raw.split(",") if t.strip()]
        return [t["name"] for t in self._catalogue()["toolsets"]]

    def skill_names(self) -> List[str]:
        raw = os.getenv("HERMES_SKILLS", "")
        if raw.strip():
            return [s.strip() for s in raw.split(",") if s.strip()]
        return [s["name"] for s in self._catalogue()["skills"]]

    def hermes_catalogue_for_prompt(self, full: bool = True) -> str:
        if not full:
            ts = ", ".join(self.toolset_names())
            sk = ", ".join(self.skill_names())
            return (f"TOOLSETS: {ts}\n\nSKILLS: {sk}\n\n"
                    "(Descriptions are supplied when you come to design the team.)")
        cat = self._catalogue()
        allowed_ts = set(self.toolset_names())
        allowed_sk = set(self.skill_names())
        lines = ['TOOLSETS (grant with the agent\'s "toolsets" field):']
        for t in cat["toolsets"]:
            if t["name"] in allowed_ts:
                lines.append(f"- {t['name']}: {t.get('desc','')}")
        for n in sorted(allowed_ts - {t["name"] for t in cat["toolsets"]}):
            lines.append(f"- {n}")
        skills = [s for s in cat["skills"] if s["name"] in allowed_sk]
        if skills or allowed_sk:
            lines.append('\nSKILLS (grant with the agent\'s "skills" field):')
            for s in skills:
                lines.append(f"- {s['name']}: {s.get('desc','')}")
            for n in sorted(allowed_sk - {s["name"] for s in cat["skills"]}):
                lines.append(f"- {n}")
        return "\n".join(lines)

    def get(self, name: str) -> Tool | None:
        return self._tools.get(name)

    def missing_credentials(self, tool_names: Set[str]) -> List[str]:
        missing: List[str] = []
        for n in tool_names:
            t = self._tools.get(n)
            if not t:
                continue
            for env in t.requires:
                if not os.getenv(env) and env not in missing:
                    missing.append(env)
        return missing

    def catalogue_for_prompt(self) -> str:
        lines = []
        for t in self._tools.values():
            creds = f" (needs {', '.join(t.requires)})" if t.requires else ""
            lines.append(f"- {t.name}: {t.description}{creds}")
        return "\n".join(lines)

    def call(self, name: str, arg: str, run_id: str = "") -> str:
        t = self._tools.get(name)
        if not t or not t.run:
            return f"[tool '{name}' not available]"
        try:
            return t.run(arg, run_id=run_id)
        except Exception as e:
            return f"[tool '{name}' failed: {e}]"


REGISTRY = ToolRegistry()
