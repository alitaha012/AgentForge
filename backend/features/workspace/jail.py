from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any, Dict, List, Tuple

from ..teams.builder import TEAMS_DIR, _safe

WORKSPACE = "workspace"

_PATTERNS = [
    (re.compile(r"\b[A-Za-z]:[\\/]\S*(?:[ ]\S*[\\/]\S*)*"), "a Windows path"),
    (re.compile(r"\\\\[^\s\"'<>|]+"), "a network share"),
    (re.compile(
        r"(?<![\w.])/(?:etc|root|home|usr|var|proc|sys|bin|opt|mnt|srv)"
        r"(?:/[^\s\"'<>|]*)?"), "a system path"),
    (re.compile(r"%[A-Za-z_]+%"), "a Windows environment variable"),
    (re.compile(r"\$(?:HOME|USERPROFILE|APPDATA|PATH)\b"), "an environment variable"),
    (re.compile(r"(?<![\w])~[\\/]\S*"), "a home-directory path"),
    (re.compile(r"(?<![\w.])(?:\.\.[\\/])+[^\s\"'<>|]*"),
     "a parent-directory step"),
]


def root_for(owner: str, team: str) -> Path:
    return TEAMS_DIR / _safe(owner) / _safe(team) / WORKSPACE


def ensure(owner: str, team: str) -> Path:
    d = root_for(owner, team)
    d.mkdir(parents=True, exist_ok=True)
    return d


def inside(root: Path, candidate: Path) -> bool:
    try:
        return candidate.resolve().is_relative_to(root.resolve())
    except (OSError, ValueError):
        return False


def resolve(root: Path, relative: str) -> Path:
    raw = (relative or "").strip()
    if not raw:
        raise ValueError("empty path")
    if raw[0] in "/\\" or re.match(r"^[A-Za-z]:", raw):
        raise ValueError(f"absolute paths are not allowed: {relative!r}")
    if "\\" in raw:
        raise ValueError(f"use '/' between folders, not '\\': {relative!r}")
    if any(part == ".." for part in raw.split("/")):
        raise ValueError(f"path leaves the workspace: {relative!r}")

    target = (root / raw).resolve()
    if not inside(root, target):
        raise ValueError(f"path leaves the workspace: {relative!r}")
    return target


def escapes(text: str) -> List[str]:
    found: List[str] = []
    for pattern, what in _PATTERNS:
        for m in pattern.finditer(text or ""):
            found.append(f"{what}: {m.group(0).strip()[:80]}")
    return found


def scrub(text: str) -> Tuple[str, List[str]]:
    found = escapes(text)
    cleaned = text or ""
    for pattern, _ in _PATTERNS:
        cleaned = pattern.sub("[path removed - use a file in the workspace]",
                              cleaned)
    return cleaned, found


STAGING = "_staging"

IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".tif",
                  ".tiff", ".svg", ".heic"}
TEXTY_SUFFIXES = {".txt", ".md", ".csv", ".tsv", ".json", ".yaml", ".yml",
                  ".xml", ".html", ".log", ".ini", ".cfg", ".py", ".js",
                  ".sql", ".sh", ".ps1"}


def kind_of(name: str) -> str:
    suffix = Path(name).suffix.lower()
    if suffix in IMAGE_SUFFIXES:
        return "image"
    if suffix == ".pdf":
        return "pdf"
    if suffix in TEXTY_SUFFIXES:
        return "text"
    return "other"


def safe_relpath(raw: str) -> str:
    parts: List[str] = []
    for seg in re.split(r"[\\/]+", (raw or "").strip()):
        seg = seg.strip()
        if not seg or seg in (".", ".."):
            continue
        cleaned = re.sub(r"[^A-Za-z0-9._ -]", "_", seg).strip(". ")
        if cleaned:
            parts.append(cleaned[:64])
    if not parts:
        return ""
    *folders, name = parts
    return "/".join(folders[:7] + [name])


def staging_dir(owner: str, session_id: str) -> Path:
    from ..teams.builder import TEAMS_DIR, safe_name as _safe
    d = TEAMS_DIR / _safe(owner) / STAGING / _safe(session_id)
    d.mkdir(parents=True, exist_ok=True)
    return d


def all_staging(owner: str) -> List[Path]:
    from ..teams.builder import TEAMS_DIR, safe_name as _safe
    root = TEAMS_DIR / _safe(owner) / STAGING
    if not root.is_dir():
        return []
    return sorted((d for d in root.iterdir() if d.is_dir()),
                  key=lambda d: d.stat().st_mtime, reverse=True)


def adopt_staged(owner: str, session_id: str, team: str) -> List[str]:
    import shutil
    src = staging_dir(owner, session_id)
    dest = ensure(owner, team)
    moved: List[str] = []
    for p in sorted(src.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(src)
        target = dest / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(p, target)
        moved.append(rel.as_posix())
    if moved:
        shutil.rmtree(src, ignore_errors=True)
    return moved


MAX_MB = int(os.getenv("AGENTFORGE_WORKSPACE_MAX_MB", "200"))
MAX_FILES = int(os.getenv("AGENTFORGE_WORKSPACE_MAX_FILES", "500"))


def usage(root: Path) -> Dict[str, Any]:
    total = files = 0
    if root.is_dir():
        for p in root.rglob("*"):
            if p.is_file():
                files += 1
                try:
                    total += p.stat().st_size
                except OSError:
                    pass
    return {"bytes": total, "files": files,
            "max_bytes": MAX_MB * 1024 * 1024, "max_files": MAX_FILES,
            "over": total > MAX_MB * 1024 * 1024 or files > MAX_FILES}


def room_for(root: Path, incoming: int) -> str:
    u = usage(root)
    if u["files"] + 1 > MAX_FILES:
        return (f"This workspace already holds {u['files']} files, which is "
                f"the limit of {MAX_FILES}. Remove some first.")
    if u["bytes"] + incoming > u["max_bytes"]:
        used = u["bytes"] / 1048576
        return (f"This workspace holds {used:.1f}MB of its {MAX_MB}MB limit, "
                f"so that file does not fit. Remove some first.")
    return ""


def is_machinery(rel: str) -> bool:
    return any(part.startswith(".") for part in rel.split("/") if part)


def listing(root: Path, limit: int = 200, machinery: bool = False) -> List[str]:
    if not root.is_dir():
        return []
    out: List[str] = []
    for p in sorted(root.rglob("*")):
        if p.is_file() and inside(root, p):
            rel = p.relative_to(root).as_posix()
            if not machinery and is_machinery(rel):
                continue
            out.append(rel)
            if len(out) >= limit:
                break
    return out


def rule_text() -> str:
    return (
        "## Your workspace\n\n"
        "You work inside one folder. It is your current directory, and it is "
        "the only place you may read or write.\n\n"
        "- Refer to files by their name alone: `sales.csv`, not a full path.\n"
        "- Never use a drive letter, a leading `/`, `~`, `..`, or an "
        "environment variable in a path.\n"
        "- If you are asked for something outside this folder, say you cannot "
        "reach it and ask for the file to be put in the workspace. Do not "
        "guess at a location on the machine.\n"
        "- Files you create stay here. Another team cannot see them, and "
        "neither can another person's agents.\n"
    )


def advice() -> str:
    return (
        "Agents are confined by this app, not by the operating system. "
        "Hermes's local terminal backend can still reach the disk if an agent "
        "writes an absolute path into a tool call. For an enforced boundary, "
        "run Hermes with the Docker terminal backend "
        "(hermes config set terminal.backend docker)."
    )
