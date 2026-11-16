"""Getting a file from the browser into a workspace, safely.

Shared by the two upload paths — a team's workspace and an interview's
staging area — because the rules are the same wherever the bytes land.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List

from fastapi import HTTPException, UploadFile

from ...config import UPLOAD_MAX_MB
from ...security import trust
from . import jail


def describe(root: Path) -> List[Dict[str, Any]]:
    """Workspace contents as the interface shows them: path, size and kind."""
    out = []
    for n in jail.listing(root):
        try:
            size = (root / n).stat().st_size
        except OSError:
            continue
        out.append({"name": n, "bytes": size, "kind": jail.kind_of(n)})
    return out


async def receive(upload: UploadFile, root: Path, rel: str) -> Dict[str, Any]:
    """Write one upload into a workspace, wherever the browser said it sat.

    `rel` is the browser's own relative path, which for a folder drop carries
    the directory structure the person is expecting to keep. It is
    attacker-controlled, so it is rebuilt segment by segment rather than
    trusted, and the final path is checked to be inside the workspace before
    a single byte is written.
    """
    raw = rel or (upload.filename or "upload")
    safe = jail.safe_relpath(raw) or "upload"
    target = root / safe
    if not jail.inside(root, target):
        raise HTTPException(400, f"bad path: {raw!r}")

    limit = UPLOAD_MAX_MB * 1024 * 1024
    size, chunks = 0, []
    while chunk := await upload.read(1 << 20):
        size += len(chunk)
        if size > limit:
            raise HTTPException(
                413, f"{safe} is over the {limit // (1024 * 1024)}MB limit")
        chunks.append(chunk)

    # Checked once the size is known, so the reason names the real number.
    full = jail.room_for(root, size)
    if full:
        raise HTTPException(413, full)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(b"".join(chunks))
    # Scanned on arrival, not on use: the person who uploaded it is here now
    # and can say whether that line is meant to be there.
    findings = trust.scan_file(target, name=safe)
    return {"name": safe, "bytes": size, "kind": jail.kind_of(safe),
            "warnings": findings}


async def receive_all(files: List[UploadFile], paths: List[str],
                      root: Path) -> List[Dict[str, Any]]:
    """One browser drop: several files, each with its own position in a folder."""
    saved = []
    for i, f in enumerate(files):
        saved.append(await receive(f, root, paths[i] if i < len(paths) else ""))
    return saved


# FastAPI needs python-multipart to parse an upload, and it raises while a
# route is being *declared*, not when it is called. Without this check a venv
# that predates the dependency cannot start the server at all: the whole app
# dies at import over one endpoint. Registering a stub instead keeps every
# other route working and turns a traceback into a sentence.
def multipart_available() -> bool:
    try:                              # the package renamed itself; accept both
        import python_multipart       # noqa: F401
        return True
    except ImportError:               # pragma: no cover
        try:
            import multipart          # noqa: F401
            return True
        except ImportError:
            return False


MULTIPART = multipart_available()

NO_MULTIPART = ("File upload needs the python-multipart package. "
                "Install it with: pip install python-multipart "
                "(or re-run scripts/run.ps1, which installs requirements).")
