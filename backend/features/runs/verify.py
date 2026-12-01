"""Checks a team's answer before it is returned: files it mentions must exist, and what it cites is compared with the sources."""
from __future__ import annotations

import io
import json
import os
import re
from pathlib import Path
from typing import Iterable, List, Optional

_CALL_KEYS = ({"name", "arguments"}, {"name", "parameters"},
              {"tool", "arguments"}, {"function", "arguments"})

_EXTS = ("csv", "md", "txt", "json", "pdf", "docx", "xlsx", "html", "yaml",
         "yml", "tsv", "log")
_FILENAME = re.compile(
    r"([\w\-.]{1,80}\.(?:" + "|".join(_EXTS) + r"))\b",
    re.IGNORECASE)

_CLAIM = re.compile(
    r"\b(saved?|wrote|writing|written|created?|creating|generated?|produced?|"
    r"output|stored?|exported?|built|building|assembled?|compiled?|"
    r"delivered?|prepared?|drafted?|populated?|filled?|converted?|renamed?|"
    r"copied|updated?|added|appended?|emitted?|dumped?|placed?|finished|"
    r"completed?|available|attached|ready|done)\b", re.IGNORECASE)

_NEGATED = re.compile(
    r"\b(does ?n[o']?t exist|do ?n[o']?t exist|not exist|no such file|"
    r"never (?:written|created|existed|wrote)|could ?n[o']?t|can ?n[o']?t|"
    r"cannot|unable to|failed to|instead of|rather than|was asked for|"
    r"will be|would be|should be|needs? to be|to be written|yet to be|"
    r"next agent|downstream|if it exists|missing)\b", re.IGNORECASE)


def looks_like_printed_tool_call(reply: str) -> bool:
    text = reply.strip()
    if not (text.startswith("{") and text.endswith("}")):
        return False
    try:
        obj = json.loads(text)
    except (ValueError, TypeError):
        head = text[:400].lower()
        return '"name"' in head and ('"arguments"' in head
                                     or '"parameters"' in head)
    if not isinstance(obj, dict):
        return False
    keys = {str(k).lower() for k in obj}
    return any(want <= keys for want in _CALL_KEYS)


def mentioned_files(reply: str) -> List[str]:
    out: List[str] = []
    for name in _FILENAME.findall(reply or ""):
        cleaned = name.strip().strip(".,;:'\"")
        if cleaned and cleaned not in out:
            out.append(cleaned)
    return out


def claimed_files(reply: str) -> List[str]:
    out: List[str] = []
    text = reply or ""
    short = len(text.strip()) <= 200
    claims_somewhere = bool(_CLAIM.search(text))
    for line in text.splitlines() or [""]:
        if _NEGATED.search(line):
            continue
        names = _FILENAME.findall(line)
        if not names:
            continue
        bare = len(line.strip()) <= sum(len(n) for n in names) + 24
        if not (short or bare or _CLAIM.search(line) or claims_somewhere):
            continue
        for name in names:
            cleaned = name.strip().strip(".,;:'\"")
            if cleaned and cleaned not in out:
                out.append(cleaned)
    return out


def missing_outputs(reply: str, workspace: Path,
                    inputs: Optional[List[str]] = None) -> List[str]:
    known = {i.lower() for i in (inputs or [])}
    gone: List[str] = []
    for name in claimed_files(reply):
        if name.lower() in known:
            continue
        p = workspace / name
        try:
            if p.is_file() and p.stat().st_size > 0:
                continue
        except OSError:
            pass
        gone.append(name)
    return gone


def check(reply: str, workspace: Path,
          inputs: Optional[List[str]] = None,
          produced: Optional[List[str]] = None) -> str:
    if looks_like_printed_tool_call(reply):
        return ("This agent printed a tool call as text instead of calling "
                "the tool, so nothing was written. It must actually invoke "
                "the tool and then report the result in plain words.")
    gone = missing_outputs(reply, workspace, inputs)
    if not gone:
        return ""
    made = [n for n in (produced or []) if n not in (inputs or [])]
    if made:
        return ("This agent reported writing " + ", ".join(gone)
                + ", which does not exist. What this turn actually wrote was "
                + ", ".join(made)
                + ". Either use that file, or write the one that was asked "
                  "for -- but do not report a name that is not on disk.")
    return ("This agent reported writing "
            + ", ".join(gone)
            + " but no such file exists in the workspace, and this turn "
              "wrote nothing at all. The work was not done, whatever the "
              "wording above says.")


def adopt_mismatch(workspace: Path, gone: Iterable[str],
                   made: Iterable[str]) -> Optional[tuple]:
    want = [g for g in gone if g]
    if len(want) != 1:
        return None
    target = want[0]
    suffix = Path(target).suffix.lower()
    if not suffix:
        return None
    cands = [m for m in made if Path(m).suffix.lower() == suffix]
    if len(cands) != 1:
        return None
    src, dst = workspace / cands[0], workspace / target
    try:
        if not src.is_file() or src.stat().st_size <= 0 or dst.exists():
            return None
        src.rename(dst)
    except OSError:
        return None
    return (cands[0], target)


_TEXTY = {".csv", ".tsv", ".md", ".txt", ".json", ".yaml", ".yml", ".log"}
_OFFICE = {".docx", ".xlsx", ".pptx"}
_CHECKABLE = _TEXTY | _OFFICE | {".pdf"}

_NUMERIC = re.compile(r"^[\s$€£]*-?[\d,._]+\s*%?$")
_PROSE = re.compile(r"[;:]|\s[\w'-]+\s+[\w'-]+\s+[\w'-]+\s")


_ZIP_PARTS = ("word/document.xml", "xl/sharedStrings.xml", "ppt/slides/")
_TAG = re.compile(r"<[^>]+>")
_WS = re.compile(r"\s+")


def _zip_text(path: Path) -> str:
    import zipfile
    try:
        with zipfile.ZipFile(path) as z:
            names = [n for n in z.namelist()
                     if n.endswith(".xml")
                     and (n.startswith(_ZIP_PARTS) or "worksheets/" in n)]
            parts = []
            for n in names[:60]:
                try:
                    parts.append(z.read(n).decode("utf-8", "replace"))
                except Exception:
                    continue
    except Exception:
        return ""
    return _WS.sub(" ", _TAG.sub(" ", "\n".join(parts)))


def read_source(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix in _TEXTY:
        try:
            return path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return ""
    if suffix in _OFFICE:
        return _zip_text(path)
    if suffix == ".pdf":
        try:
            from pypdf import PdfReader
            return "\n".join((pg.extract_text() or "")
                              for pg in PdfReader(str(path)).pages)
        except Exception:
            return ""
    return ""


def corpus(paths: Iterable[Path]) -> str:
    return "\n".join(read_source(p) for p in paths).lower()


_CODE = re.compile(r"\b[A-Za-z]{1,6}[-_]?\d{2,}[A-Za-z0-9-]*\b")


def _codes(text: str) -> List[str]:
    out: List[str] = []
    for m in _CODE.findall(text):
        if m.lower() not in (c.lower() for c in out):
            out.append(m)
    return out


def _rows(text: str) -> List[List[str]]:
    import csv
    best: List[List[str]] = []
    for delim in (",", "\t", "|"):
        try:
            rows = [r for r in csv.reader(io.StringIO(text), delimiter=delim)
                    if any(c.strip() for c in r)]
        except csv.Error:
            continue
        body = rows[1:60]
        wide = [len(r) for r in body if len(r) > 1]
        if len(wide) < 2:
            continue
        shapes = {n for n in wide if wide.count(n) >= 2}
        if not shapes:
            continue
        keep = [r for r in body if len(r) in shapes]
        if len(keep) > len(best):
            best = keep
    return best


def identifiers(text: str) -> List[str]:
    rows = _rows(text)
    if not rows:
        return _codes(text)
    out: List[str] = []
    for row in rows:
        for cell in row:
            cell = cell.strip().strip('"').strip()
            if (not cell or len(cell) > 40 or _NUMERIC.match(cell)
                    or _PROSE.search(" " + cell + " ")):
                continue
            if not re.search(r"[A-Za-z]", cell):
                continue
            if cell.lower() not in (c.lower() for c in out):
                out.append(cell)
    return out


def ungrounded_rows(text: str, source_text: str):
    rows = _rows(text)
    judged, bad = 0, []
    for n, row in enumerate(rows, start=2):
        ids = []
        for cell in row:
            cell = cell.strip().strip('"').strip()
            if (not cell or len(cell) > 40 or _NUMERIC.match(cell)
                    or _PROSE.search(" " + cell + " ")
                    or not re.search(r"[A-Za-z]", cell)):
                continue
            ids.append(cell)
        if not ids:
            continue
        judged += 1
        if len(ids) >= MIN_IDS_PER_ROW and all(
                c.lower() not in source_text for c in ids):
            bad.append((n, ids))
    return judged, bad


def ungrounded(text: str, source_text: str) -> List[str]:
    return [c for c in identifiers(text) if c.lower() not in source_text]


GROUNDING_FLOOR = 0.40
MIN_IDENTIFIERS = 4

ROW_FLOOR = 0.15
MIN_BAD_ROWS = 2
MIN_ROWS_JUDGED = 3
MIN_IDS_PER_ROW = 2


def grounding_problem(produced: Path, sources: Iterable[Path]) -> str:
    if os.getenv("AGENTFORGE_GROUNDING", "on").strip().lower() == "off":
        return ""
    if produced.suffix.lower() not in _CHECKABLE:
        return ""
    text = read_source(produced)
    found = identifiers(text)
    if len(found) < MIN_IDENTIFIERS:
        return ""
    srcs = list(sources)
    if any(not read_source(p).strip() for p in srcs if p.is_file()):
        return ""
    source_text = corpus(srcs)
    if not source_text.strip():
        return ""
    judged, bad = ungrounded_rows(text, source_text)
    if judged >= MIN_ROWS_JUDGED and len(bad) >= MIN_BAD_ROWS \
            and len(bad) / judged >= ROW_FLOOR:
        where = ", ".join(
            f"row {n} ({', '.join(ids[:3])})" for n, ids in bad[:4])
        more = "…" if len(bad) > 4 else ""
        return (f"{produced.name} contains rows that do not come from the "
                f"data: {len(bad)} of {judged} rows name only things that "
                f"appear in none of the files it could have read — {where}"
                f"{more}. Re-derive those rows from the actual input files "
                f"rather than writing plausible values.")

    missing = [c for c in found if c.lower() not in source_text]
    known = (len(found) - len(missing)) / len(found)
    if known >= GROUNDING_FLOOR:
        return ""
    sample = ", ".join(missing[:6]) + ("…" if len(missing) > 6 else "")
    return (f"{produced.name} does not appear to come from the data: "
            f"{len(missing)} of {len(found)} identifiers in it "
            f"({sample}) appear in none of the files it could have read. "
            f"Re-derive it from the actual input files rather than writing "
            f"plausible values.")
