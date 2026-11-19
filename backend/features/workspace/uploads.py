from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List

from fastapi import HTTPException, UploadFile

from ...config import UPLOAD_MAX_MB
from ...security import trust
from . import jail


def describe(root: Path) -> List[Dict[str, Any]]:
    out = []
    for n in jail.listing(root):
        try:
            size = (root / n).stat().st_size
        except OSError:
            continue
        out.append({"name": n, "bytes": size, "kind": jail.kind_of(n)})
    return out


async def receive(upload: UploadFile, root: Path, rel: str) -> Dict[str, Any]:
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

    full = jail.room_for(root, size)
    if full:
        raise HTTPException(413, full)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(b"".join(chunks))
    findings = trust.scan_file(target, name=safe)
    return {"name": safe, "bytes": size, "kind": jail.kind_of(safe),
            "warnings": findings}


async def receive_all(files: List[UploadFile], paths: List[str],
                      root: Path) -> List[Dict[str, Any]]:
    saved = []
    for i, f in enumerate(files):
        saved.append(await receive(f, root, paths[i] if i < len(paths) else ""))
    return saved


def multipart_available() -> bool:
    try:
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
