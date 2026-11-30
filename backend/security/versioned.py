from __future__ import annotations

import re
from pathlib import Path

_REF = re.compile(r'((?:src|href)=")(/static/[^"?#]+\.(?:js|css|mjs))(")')


def render(index_path: Path, frontend_dir: Path) -> str:
    html = index_path.read_text(encoding="utf-8")

    def stamp(m: re.Match) -> str:
        rel = m.group(2)[len("/static/"):]
        try:
            v = int((frontend_dir / rel).stat().st_mtime)
        except OSError:
            return m.group(0)
        return f"{m.group(1)}{m.group(2)}?v={v}{m.group(3)}"

    return _REF.sub(stamp, html)
