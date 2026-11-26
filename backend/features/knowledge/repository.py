"""Where a team's documents and their searchable passages are kept.

Search uses SQLite's built-in FTS5 index ranked by BM25: no extra packages,
no embedding service, and exact words (a product code, a clause number, a
name) are found reliably, which is where plain vector search is weakest. If
this SQLite build has no FTS5, search falls back to counting query words in
the passages, slower but the same behaviour.

Every query carries the team id, taken from the run on the server side, so a
team can only ever read its own documents.
"""
from __future__ import annotations

import json
import re
import sqlite3
import time
from typing import Any, Dict, List, Optional, Tuple

from ...config import int_env
from ...core.db import DB, LOCK, nid

MAX_DOCS = int_env("AGENTFORGE_KB_MAX_DOCS", 50)
MAX_CHUNKS = int_env("AGENTFORGE_KB_MAX_CHUNKS", 3000)
MAX_FILE_BYTES = int_env("AGENTFORGE_KB_MAX_FILE_MB", 5) * 1024 * 1024
MAX_QUERY_TERMS = 12

_STOP = frozenset(
    "a an and are as at be but by for from has have how i if in into is it its "
    "me my no not of on or our so than that the their then there these they "
    "this to us was we were what when where which who why will with you your "
    "does do did can could should would about".split())
_WORD = re.compile(r"\w+", re.UNICODE)


def _init_fts() -> bool:
    try:
        with LOCK:
            DB.execute("CREATE VIRTUAL TABLE IF NOT EXISTS kb_fts USING fts5("
                       "text, section, tokenize='porter unicode61 "
                       "remove_diacritics 2')")
            DB.commit()
        return True
    except sqlite3.OperationalError:
        return False


FTS = _init_fts()


def terms(query: str) -> List[str]:
    """The words worth searching for, lower-cased, without filler words."""
    seen: List[str] = []
    for w in _WORD.findall((query or "").lower()):
        if (w in _STOP and len(w) < 6) or len(w) < 2 and not w.isdigit():
            continue
        if w not in seen:
            seen.append(w)
    return seen[:MAX_QUERY_TERMS]


def match_expr(query: str) -> str:
    """An FTS5 expression from plain words: each one quoted, so nothing a
    user or an agent types can be read as search syntax."""
    return " OR ".join(f'"{t}"' for t in terms(query))


def _doc(row: sqlite3.Row) -> Dict[str, Any]:
    d = dict(row)
    try:
        d["warnings"] = json.loads(d.get("warnings") or "[]")
    except ValueError:
        d["warnings"] = []
    return d


def list_docs(team_id: str) -> List[Dict[str, Any]]:
    rows = DB.execute("SELECT * FROM kb_docs WHERE team_id=? ORDER BY created DESC",
                      (team_id,)).fetchall()
    return [_doc(r) for r in rows]


def get_doc(team_id: str, doc_id: str) -> Optional[Dict[str, Any]]:
    row = DB.execute("SELECT * FROM kb_docs WHERE id=? AND team_id=?",
                     (doc_id, team_id)).fetchone()
    return _doc(row) if row else None


def totals(team_id: str) -> Dict[str, int]:
    r = DB.execute("SELECT COUNT(*) d, COALESCE(SUM(chunks),0) c FROM kb_docs "
                   "WHERE team_id=?", (team_id,)).fetchone()
    return {"docs": r["d"], "chunks": r["c"]}


def _drop(team_clause: str, arg: str) -> int:
    ids = [r["id"] for r in DB.execute(
        f"SELECT id FROM kb_chunks WHERE {team_clause}", (arg,))]
    if FTS:
        for i in range(0, len(ids), 500):
            part = ids[i:i + 500]
            DB.execute("DELETE FROM kb_fts WHERE rowid IN (%s)"
                       % ",".join("?" * len(part)), part)
    DB.execute(f"DELETE FROM kb_chunks WHERE {team_clause}", (arg,))
    return len(ids)


def delete_doc(team_id: str, doc_id: str) -> bool:
    with LOCK:
        if not get_doc(team_id, doc_id):
            return False
        _drop("doc_id=?", doc_id)
        DB.execute("DELETE FROM kb_docs WHERE id=?", (doc_id,))
        DB.commit()
    return True


def delete_team(team_id: str) -> int:
    with LOCK:
        n = _drop("team_id=?", team_id)
        DB.execute("DELETE FROM kb_docs WHERE team_id=?", (team_id,))
        DB.commit()
    return n


def add_document(team_id: str, title: str, source: str, kind: str, size: int,
                 passages: List[Tuple[str, str]],
                 warnings: Optional[list] = None) -> Dict[str, Any]:
    """Store a document and its passages. A document with the same title
    replaces the old one, so re-uploading an updated file refreshes it.
    Raises ValueError (message safe to show) when a limit would be passed."""
    title = " ".join((title or "Untitled").split())[:200] or "Untitled"
    with LOCK:
        same = DB.execute("SELECT id FROM kb_docs WHERE team_id=? AND "
                          "lower(title)=lower(?)", (team_id, title)).fetchone()
        had = get_doc(team_id, same["id"]) if same else None
        have = totals(team_id)
        docs = have["docs"] - (1 if had else 0)
        chunks = have["chunks"] - (had["chunks"] if had else 0)
        if docs >= MAX_DOCS:
            raise ValueError(f"This team already has {MAX_DOCS} documents. "
                             "Remove one first.")
        if chunks + len(passages) > MAX_CHUNKS:
            raise ValueError("This would take the knowledge base past its size "
                             f"limit ({MAX_CHUNKS} passages). Remove a document "
                             "or add a smaller one.")
        if had:
            _drop("doc_id=?", had["id"])
            DB.execute("DELETE FROM kb_docs WHERE id=?", (had["id"],))
        doc = {"id": nid(), "team_id": team_id, "title": title,
               "source": (source or "")[:500], "kind": kind, "bytes": size,
               "chunks": len(passages), "created": time.time()}
        DB.execute("INSERT INTO kb_docs (id,team_id,title,source,kind,bytes,"
                   "chunks,warnings,created) VALUES (?,?,?,?,?,?,?,?,?)",
                   (doc["id"], team_id, title, doc["source"], kind, size,
                    len(passages), json.dumps(warnings or [], ensure_ascii=False),
                    doc["created"]))
        for i, (section, text) in enumerate(passages):
            cur = DB.execute("INSERT INTO kb_chunks (doc_id,team_id,ord,section,"
                             "text) VALUES (?,?,?,?,?)",
                             (doc["id"], team_id, i, section, text))
            if FTS:
                DB.execute("INSERT INTO kb_fts (rowid,text,section) VALUES (?,?,?)",
                           (cur.lastrowid, text, section))
        DB.commit()
    doc["warnings"] = warnings or []
    doc["replaced"] = bool(had)
    return doc


def _fallback(team_id: str, words: List[str], k: int) -> List[Dict[str, Any]]:
    rows = DB.execute(
        "SELECT c.id, c.doc_id, c.ord, c.section, c.text, d.title FROM kb_chunks c "
        "JOIN kb_docs d ON d.id=c.doc_id WHERE c.team_id=?", (team_id,)).fetchall()
    scored = []
    for r in rows:
        low = r["text"].lower()
        hits = sum(low.count(w) for w in words)
        if hits:
            scored.append((hits / (1 + len(low) / 2000.0), r))
    scored.sort(key=lambda x: -x[0])
    return [{"id": r["id"], "doc_id": r["doc_id"], "title": r["title"],
             "section": r["section"], "ord": r["ord"], "text": r["text"],
             "score": round(s, 3)} for s, r in scored[:k]]


def search(team_id: str, query: str, k: int = 5) -> List[Dict[str, Any]]:
    """The best passages for a query, best first."""
    words = terms(query)
    if not team_id or not words:
        return []
    k = max(1, min(int(k), 8))
    if not FTS:
        return _fallback(team_id, words, k)
    try:
        rows = DB.execute(
            "SELECT c.id, c.doc_id, c.ord, c.section, c.text, d.title, "
            "bm25(kb_fts, 1.0, 0.6) AS rank FROM kb_fts "
            "JOIN kb_chunks c ON c.id = kb_fts.rowid "
            "JOIN kb_docs d ON d.id = c.doc_id "
            "WHERE kb_fts MATCH ? AND c.team_id = ? ORDER BY rank LIMIT ?",
            (match_expr(query), team_id, k)).fetchall()
    except sqlite3.OperationalError:
        return _fallback(team_id, words, k)
    return [{"id": r["id"], "doc_id": r["doc_id"], "title": r["title"],
             "section": r["section"], "ord": r["ord"], "text": r["text"],
             "score": round(-r["rank"], 3)} for r in rows]


def titles(team_id: str, limit: int = 8) -> List[str]:
    return [r["title"] for r in DB.execute(
        "SELECT title FROM kb_docs WHERE team_id=? ORDER BY created DESC LIMIT ?",
        (team_id, limit))]
