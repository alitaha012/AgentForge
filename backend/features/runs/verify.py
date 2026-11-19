"""Did the agent do what it said it did?

A weak model does not fail loudly. Asked to write a file, it emits the tool
call as *text* -- `{"name": "write_file", "arguments": {...}}` -- and the
harness stores that string as the agent's answer. Every downstream agent then
"reads" a file that was never created and invents its contents, and the
supervisor reports a complete run. Four green agents, a confident summary,
and an empty workspace.

So a claim is not evidence. After an agent answers, we check the workspace
for what it says it produced, and turn an unsupported claim into a failure
the supervisor can see and retry. This is cheap, deterministic, and catches
the one failure mode that no amount of prompting removes: a model that would
rather answer than admit it could not.

Nothing here judges content. A file that exists but holds nonsense is a
different problem, and not one a filesystem check can settle.
"""
from __future__ import annotations

import io
import json
import os
import re
from pathlib import Path
from typing import Iterable, List, Optional

# A reply that is nothing but a tool-call envelope. The model described the
# call instead of making it.
_CALL_KEYS = ({"name", "arguments"}, {"name", "parameters"},
              {"tool", "arguments"}, {"function", "arguments"})

# file.ext -- conservative on purpose. Extensions an agent in this system is
# plausibly asked to write; a bare word with a dot in it is not a filename.
_EXTS = ("csv", "md", "txt", "json", "pdf", "docx", "xlsx", "html", "yaml",
         "yml", "tsv", "log")
# No spaces: a filename is one token. Allowing them made the pattern eat the
# whole sentence around it ("I saved the result to out.md" matched entire).
_FILENAME = re.compile(
    r"([\w\-.]{1,80}\.(?:" + "|".join(_EXTS) + r"))\b",
    re.IGNORECASE)

# "saved to X", "wrote X", "built X", "X is ready" -- a claim of authorship
# rather than a passing mention of an input file.
#
# This list used to be short, and on 18 Nov that cost the whole attribution
# of a run: four agents reported their work as "returns_analysis.md -- highest
# return rate ...", "Built quarterly_review.xlsx with four sheets", and
# "decisions.md -- 3 real decisions found". Not one of those verbs was here,
# so not one of those files was credited to its author, and the one agent
# that happened to write "I wrote policy_rules.md" was the only one shown in
# Delivered under its own name. The lesson is not "add built": it is that an
# agent's report of its own work does not come in a fixed vocabulary. The
# list is wider now, and -- more to the point -- attribution no longer
# depends on it at all (see `mentioned_files`), so a verb missing from here
# costs an existence check at worst, never the credit.
_CLAIM = re.compile(
    r"\b(saved?|wrote|writing|written|created?|creating|generated?|produced?|"
    r"output|stored?|exported?|built|building|assembled?|compiled?|"
    r"delivered?|prepared?|drafted?|populated?|filled?|converted?|renamed?|"
    r"copied|updated?|added|appended?|emitted?|dumped?|placed?|finished|"
    r"completed?|available|attached|ready|done)\b", re.IGNORECASE)

# The other half of the same question. A filename can appear in a reply as
# something the agent did NOT write: because the verifier's own complaint was
# quoted back ("reported writing X, which does not exist"), because the file
# is someone else's next job, or because the agent is saying it could not.
# Those sentences must never be read as claims -- without this, the message
# we hand an agent on a failed turn becomes a fresh false claim on the turn
# after, and the agent is blamed for our own words.
_NEGATED = re.compile(
    r"\b(does ?n[o']?t exist|do ?n[o']?t exist|not exist|no such file|"
    r"never (?:written|created|existed|wrote)|could ?n[o']?t|can ?n[o']?t|"
    r"cannot|unable to|failed to|instead of|rather than|was asked for|"
    r"will be|would be|should be|needs? to be|to be written|yet to be|"
    r"next agent|downstream|if it exists|missing)\b", re.IGNORECASE)


def looks_like_printed_tool_call(reply: str) -> bool:
    """True when the whole reply is a tool call rendered as text."""
    text = reply.strip()
    if not (text.startswith("{") and text.endswith("}")):
        return False
    try:
        obj = json.loads(text)
    except (ValueError, TypeError):
        # Truncated or near-JSON still counts: a reply that opens with
        # {"name": ... "arguments" is not an answer by any reading.
        head = text[:400].lower()
        return '"name"' in head and ('"arguments"' in head
                                     or '"parameters"' in head)
    if not isinstance(obj, dict):
        return False
    keys = {str(k).lower() for k in obj}
    return any(want <= keys for want in _CALL_KEYS)


def mentioned_files(reply: str) -> List[str]:
    """Every filename in the reply, with no judgement about authorship.

    Attribution asks a different question from verification. Verification
    asks "is this agent asserting it wrote a file that is not there?", which
    has to be careful: a passing mention of an input, or a quoted complaint,
    must not count. Attribution asks only "which of the files that appeared
    during this agent's turn does it name?" -- and there the candidates are
    already narrowed to files that changed on disk inside this agent's own
    window and that no other agent has claimed. A name in the reply is
    enough; no verb needs to be present, and requiring one is what lost the
    credit for three agents out of four in the 18 Nov parallel run.
    """
    out: List[str] = []
    for name in _FILENAME.findall(reply or ""):
        cleaned = name.strip().strip(".,;:'\"")
        if cleaned and cleaned not in out:
            out.append(cleaned)
    return out


def claimed_files(reply: str) -> List[str]:
    """Filenames the agent appears to say it produced.

    A reply is an agent's report on its own work, so a filename in it is an
    output by default. Two things take that default away: a sentence that
    disclaims authorship (`_NEGATED` -- "does not exist", "could not",
    "should be"), and -- upstream of this -- being an input, which
    `missing_outputs` filters, since naming a file you read is a reference
    and not a claim.

    The claim verbs still matter, but only to widen the net: a reply whose
    lines are prose gets checked line by line, and a line without a verb
    counts anyway when the reply elsewhere claims authorship, when the line
    is essentially just a filename, or when the whole reply is short enough
    that naming a file IS the answer. The default used to be the other way
    round -- a line with no verb from the list was not a claim at all -- and
    that quietly exempted a whole shape of report ("foo.md -- summary of
    results") from being verified.
    """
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
        # A line that is little more than its filenames is a report of
        # output whatever words surround it.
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
    """Files the agent claims to have produced that are not on disk.

    `inputs` are files that were already there; naming one of those is a
    reference, not a claim, so it never counts as missing.
    """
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
    """"" when the answer is supported, else why it is not.

    The message is handed straight back to the agent, so it has to be true
    and actionable. There are three outcomes, not two:

      - the claim matches what is on disk: nothing to say.
      - the claim is false and the turn wrote nothing: the work was not done.
      - the claim is false but the turn DID write something, under another
        name. Telling that agent "the work was not done" is a lie it cannot
        act on. On 18 Nov that cost six turns: an agent asked for
        store_review_brief.docx saved board_brief.docx, was told nothing had
        been written, and the supervisor re-sent the same instruction five
        times while the finished document sat in the workspace.

    The third case still fails -- the supervisor has to reconcile the name --
    but it fails with what actually happened, which takes one turn to fix
    instead of five.
    """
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
    """Resolve a name mismatch ourselves instead of arguing about it.

    The commonest way a competent agent fails: it does the work, writes the
    file, and saves it under a name one word off the one it was asked for.
    It then reports the name it was asked for, because that is the name in
    its instructions. Telling it so is useless -- on 18 Nov brief_writer was
    told three times that quarterly_review_brief.docx did not exist while
    quarterly_brief.docx sat finished beside it; the second and third turns
    wrote nothing at all, and the run ended with no brief.

    Nothing about that needs a model. If the turn produced exactly one new
    file of the same kind as the one claimed, that file IS the deliverable
    and the name is clerical. We rename it and let the turn pass. Where it is
    genuinely ambiguous -- no candidate, or several of the same kind -- we
    say what happened and let the supervisor sort it out.

    Returns (from_name, to_name) on a successful rename, else None.
    """
    want = [g for g in gone if g]
    if len(want) != 1:
        return None                    # one missing name, or we are guessing
    target = want[0]
    suffix = Path(target).suffix.lower()
    if not suffix:
        return None
    cands = [m for m in made if Path(m).suffix.lower() == suffix]
    if len(cands) != 1:
        return None                    # nothing to adopt, or a real choice
    src, dst = workspace / cands[0], workspace / target
    try:
        if not src.is_file() or src.stat().st_size <= 0 or dst.exists():
            return None
        src.rename(dst)
    except OSError:
        return None
    return (cands[0], target)



# ---------------------------------------------------------------- grounding
#
# File-existence checking catches an agent that did nothing and said it did.
# It cannot catch an agent that did something and made it up. On 18 Nov a
# worker produced a sales rollup for regions "Northeast, Southeast, West"
# and products "Product A" through "Product F" -- not one of which appears
# in the source CSV, which has North, South, Europe, UK and PX-100..PX-500.
# The file existed and was non-empty, so verification passed it, and every
# downstream agent would have built on it.
#
# The cheap, deterministic catch: a derived file's identifiers should come
# from somewhere. Names, codes and labels are copied forward from inputs --
# numbers are computed, so they are not checked here. When most of the
# identifiers in a produced file appear nowhere in anything it could have
# read, the file was not derived from the data.

_TEXTY = {".csv", ".tsv", ".md", ".txt", ".json", ".yaml", ".yml", ".log"}
_OFFICE = {".docx", ".xlsx", ".pptx"}
# Every format we can read is a format we can check. Leaving the
# deliverables out would check the working files and not the output.
_CHECKABLE = _TEXTY | _OFFICE | {".pdf"}

# A cell worth checking: short, not a number, not prose. Prose cells are
# written by the agent and are legitimately new text; an identifier is not.
_NUMERIC = re.compile(r"^[\s$€£]*-?[\d,._]+\s*%?$")
# An identifier is a name or a code: one or two words. Three or more is a
# sentence fragment. A policy extract is prose whose lines can happen to
# share a comma count, so the shape heuristic alone called it a table and
# then accused "is marked part-quarter" of being an invented identifier.
# Dropping a candidate only narrows what is checked; keeping prose produces
# a false accusation, which is far more expensive.
# Three or more words is a sentence fragment, not an identifier. The token
# class has to span hyphens and apostrophes: \w+ stops at the hyphen, so
# "is marked part-quarter" read as two words and survived, which is how a
# policy extract came to be accused of inventing its own prose.
_PROSE = re.compile(r"[;:]|\s[\w'-]+\s+[\w'-]+\s+[\w'-]+\s")


# Office formats are zip archives of XML. Reading them needs no library at
# all, which matters: the deliverables are the files the person actually
# receives, and leaving them unchecked would mean the least verified artefact
# in the system is the one that leaves it.
_ZIP_PARTS = ("word/document.xml", "xl/sharedStrings.xml", "ppt/slides/")
_TAG = re.compile(r"<[^>]+>")
_WS = re.compile(r"\s+")


def _zip_text(path: Path) -> str:
    """Visible text of a .docx / .xlsx / .pptx, without a dependency."""
    import zipfile
    try:
        with zipfile.ZipFile(path) as z:
            names = [n for n in z.namelist()
                     if n.endswith(".xml")
                     and (n.startswith(_ZIP_PARTS) or "worksheets/" in n)]
            parts = []
            for n in names[:60]:                 # a cap, not a sample bias:
                try:                             # real documents are small
                    parts.append(z.read(n).decode("utf-8", "replace"))
                except Exception:
                    continue
    except Exception:
        return ""
    # "<c><v>7843</v></c>" -> "7843 ", so cells and runs stay separated
    return _WS.sub(" ", _TAG.sub(" ", "\n".join(parts)))


def read_source(path: Path) -> str:
    """Best-effort text of any file an agent may have read or written.

    Everything that can be read without a hard dependency is read. A PDF
    needs pypdf; where it is absent that file contributes nothing, which
    weakens the check rather than breaking it.
    """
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
    """Everything the agent could legitimately have copied from, lowercased."""
    return "\n".join(read_source(p) for p in paths).lower()


# A code is a token carrying letters and digits: PX-100, INV-2045, C-101,
# BIL-5512. These are always copied, never composed, so an unknown one is a
# strong signal. Prose words are not checked at all -- a summary legitimately
# contains words that appear in no input, and accusing it of invention would
# make the whole check untrustworthy.
_CODE = re.compile(r"\b[A-Za-z]{1,6}[-_]?\d{2,}[A-Za-z0-9-]*\b")


def _codes(text: str) -> List[str]:
    """Code-like tokens, for a file with no delimiters to read."""
    out: List[str] = []
    for m in _CODE.findall(text):
        if m.lower() not in (c.lower() for c in out):
            out.append(m)
    return out


def _rows(text: str) -> List[List[str]]:
    """Parse as a delimited table, or return [] if it is not one.

    Uses a real CSV parser rather than splitting on commas: a quoted cell
    may contain a comma ("over limit by 23,900; escalate"), and a regex
    split turns that into inconsistent field counts and a file that silently
    drops out of checking. Tab and pipe files are handled the same way.
    """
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
        # A shape that recurs is a table; a shape that appears once is a
        # sentence that happened to contain a comma. Several shapes can
        # recur in one file -- a rollup often has a second section with a
        # different column count -- and demanding one global shape let a
        # fabricated two-section file slip through unchecked.
        shapes = {n for n in wide if wide.count(n) >= 2}
        if not shapes:
            continue
        keep = [r for r in body if len(r) in shapes]
        if len(keep) > len(best):
            best = keep
    return best


def identifiers(text: str) -> List[str]:
    """Identifiers worth grounding, whatever shape the file is.

    A delimited file is read cell by cell. Anything else -- a document, a
    spreadsheet flattened out of its XML, a prose summary -- is read for
    codes only, which is the part of it that must have been copied.
    """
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
    """Rows whose every identifier is unknown, with their row numbers.

    A whole-file ratio asks "is this file mostly real?", which a file that
    is mostly real and partly invented passes. Fabrication is not spread
    evenly: it arrives as rows -- a supplier that does not exist, a store
    that was never in the data -- sitting beside rows that are perfectly
    good. Judging each row catches that, and says which rows, which is
    something an agent can act on.

    A row with no identifiers at all (a totals line, a spacer) is not
    evidence either way and is not counted.
    """
    rows = _rows(text)
    judged, bad = 0, []
    for n, row in enumerate(rows, start=2):        # row 1 is the header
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
        # One unknown identifier on a row is a label the agent wrote for
        # itself. Two or more, and the row is claiming to be data.
        if len(ids) >= MIN_IDS_PER_ROW and all(
                c.lower() not in source_text for c in ids):
            bad.append((n, ids))
    return judged, bad


def ungrounded(text: str, source_text: str) -> List[str]:
    """Identifiers in `text` that appear nowhere in `source_text`."""
    return [c for c in identifiers(text) if c.lower() not in source_text]


# Below this share of known identifiers, the file was not derived from the
# data it was supposed to be derived from. Set generously: a derived file
# legitimately introduces some labels of its own, and a false accusation
# here costs more than a missed one, because the answer key catches what
# this misses but nothing recovers trust in a check that cries wolf.
GROUNDING_FLOOR = 0.40
MIN_IDENTIFIERS = 4

# Row-level thresholds, set from the real files rather than guessed. Genuine
# outputs do contain rows that name nothing in the data -- TOTAL_CHARGEABLE,
# recoverable_total_usd, UNRESOLVED -- and one of those files sat at a higher
# ungrounded ratio (0.38) than a deliberately part-fabricated one (0.33), so
# no ratio can separate them. What separates them is shape: a summary label
# is ONE invented identifier on its row; an invented data row carries
# several. Counting only rows with two or more unknown identifiers put every
# real file at 0 or 1 and both fabricated files at 3 or more.
ROW_FLOOR = 0.15
MIN_BAD_ROWS = 2
MIN_ROWS_JUDGED = 3
MIN_IDS_PER_ROW = 2


def grounding_problem(produced: Path, sources: Iterable[Path]) -> str:
    """"" if the file looks derived from its sources, else why it does not."""
    if os.getenv("AGENTFORGE_GROUNDING", "on").strip().lower() == "off":
        return ""
    if produced.suffix.lower() not in _CHECKABLE:
        return ""                          # a format we cannot read at all
    text = read_source(produced)
    found = identifiers(text)
    if len(found) < MIN_IDENTIFIERS:
        return ""                          # too little to judge
    # A source we could not read is a source the file may legitimately have
    # come from. Judging anyway means accusing a faithful extract of being
    # invented because the evidence for it was in a format we skipped.
    srcs = list(sources)
    if any(not read_source(p).strip() for p in srcs if p.is_file()):
        return ""
    source_text = corpus(srcs)
    if not source_text.strip():
        return ""                          # nothing readable to ground against
    # Row by row first: localised invention is what a file-level ratio
    # cannot see, because the good rows outvote the invented ones.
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
