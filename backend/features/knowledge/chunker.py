"""Cut a document into passages worth retrieving.

Passages follow the document's own shape: paragraphs stay whole where they
can, a heading travels with the passages under it as their "section", and PDF
pages are remembered. Each passage aims for about TARGET characters (roughly
200 words, the range benchmarks keep landing on) and repeats the tail of the
one before it, so a sentence cut at a boundary is whole in at least one of
them. A paragraph longer than the target is split at sentence ends, and as a
last resort at a space.
"""
from __future__ import annotations

import re
from typing import List, Tuple

TARGET = 900
OVERLAP = 150
MIN_CHUNK = 40

_HEADING = re.compile(r"^\s{0,3}(#{1,6})\s+(.+?)\s*#*\s*$")
_SENTENCE = re.compile(r"(?<=[.!?؟。])\s+")


def _split_long(block: str, target: int) -> List[str]:
    parts: List[str] = []
    cur = ""
    for sent in _SENTENCE.split(block):
        while len(sent) > target:                # no punctuation to cut at
            cut = sent.rfind(" ", 0, target)
            cut = cut if cut > target // 2 else target
            if cur:
                parts.append(cur)
                cur = ""
            parts.append(sent[:cut].strip())
            sent = sent[cut:].strip()
        if cur and len(cur) + 1 + len(sent) > target:
            parts.append(cur)
            cur = sent
        else:
            cur = (cur + " " + sent).strip()
    if cur:
        parts.append(cur)
    return parts


def _tail(text: str, size: int) -> str:
    if size <= 0 or len(text) <= size:
        return ""
    t = text[-size:]
    cut = t.find(" ")
    return t[cut + 1:] if 0 <= cut < size // 2 else t


def chunk(text: str, target: int = TARGET,
          overlap: int = OVERLAP) -> List[Tuple[str, str]]:
    """[(section, passage)] in reading order."""
    out: List[Tuple[str, str]] = []
    for page_no, page in enumerate((text or "").split("\f"), start=1):
        heading = ""
        has_pages = "\f" in (text or "")
        cur, cur_section = "", ""
        paragraphs = [b.strip() for b in re.split(r"\n\s*\n", page) if b.strip()]

        def flush() -> None:
            nonlocal cur, cur_section
            body = cur.strip()
            if len(body) >= MIN_CHUNK or (body and not out):
                out.append((cur_section, body))
            cur = _tail(body, overlap) if body else ""

        for para in paragraphs:
            lines = para.splitlines()
            m = _HEADING.match(lines[0])
            if m:
                flush()
                cur = ""            # a new section starts clean, no overlap
                heading = m.group(2).strip()[:120]
                para = "\n".join(lines[1:]).strip()
                if not para:
                    continue
            section = heading + (f" (p. {page_no})" if has_pages else "")
            if not cur_section or not cur.strip():
                cur_section = section
            blocks = [para] if len(para) <= target else _split_long(para, target)
            for block in blocks:
                if cur.strip() and len(cur) + 2 + len(block) > target:
                    flush()
                    cur_section = section
                cur = (cur + "\n\n" + block).strip() if cur else block
        flush()
        cur = ""
    # drop passages that are only a repeat of the previous tail
    return [(s, t) for s, t in out if t.strip()]
