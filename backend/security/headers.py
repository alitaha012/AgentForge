"""Security headers for every response, including a Content-Security-Policy built from the page's inline scripts."""
from __future__ import annotations

import base64
import hashlib
import os
import re
from pathlib import Path
from typing import Dict, List, Tuple

_cache: Dict[str, Tuple[float, List[str], List[str]]] = {}

_SCRIPT = re.compile(r"<script(?![^>]*\bsrc=)[^>]*>(.*?)</script>", re.S | re.I)
_STYLE = re.compile(r"<style[^>]*>(.*?)</style>", re.S | re.I)


def _sha(text: str) -> str:
    digest = hashlib.sha256(text.encode("utf-8")).digest()
    return "'sha256-" + base64.b64encode(digest).decode("ascii") + "'"


def inline_hashes(path: Path) -> Tuple[List[str], List[str]]:
    try:
        stamp = path.stat().st_mtime
    except OSError:
        return [], []
    hit = _cache.get(str(path))
    if hit and hit[0] == stamp:
        return hit[1], hit[2]

    html = path.read_text(encoding="utf-8", errors="replace")
    scripts = [_sha(m.group(1)) for m in _SCRIPT.finditer(html)]
    styles = [_sha(m.group(1)) for m in _STYLE.finditer(html)]
    _cache[str(path)] = (stamp, scripts, styles)
    return scripts, styles


def policy(index_path: Path) -> str:
    scripts, _styles = inline_hashes(index_path)
    return "; ".join([
        "default-src 'self'",
        "script-src 'self' 'wasm-unsafe-eval' " + " ".join(scripts),
        "worker-src 'self' blob:",
        "style-src 'self' 'unsafe-inline'",
        "img-src 'self' data: blob:",
        "media-src 'self' blob:",
        "connect-src 'self'",
        "font-src 'self'",
        "object-src 'none'",
        "base-uri 'none'",
        "form-action 'self'",
        "frame-ancestors 'none'",
    ])


HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "camera=(self), geolocation=(), microphone=(self)",
    "Cross-Origin-Opener-Policy": "same-origin",
}


def apply(response, index_path: Path) -> None:
    for k, v in HEADERS.items():
        response.headers.setdefault(k, v)
    if os.getenv("AGENTFORGE_CSP", "1") == "1":
        response.headers.setdefault("Content-Security-Policy",
                                    policy(index_path))
