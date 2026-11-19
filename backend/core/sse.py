
from __future__ import annotations

import json
from typing import Any, Dict

MEDIA_TYPE = "text/event-stream"

HEADERS = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}


def sse(obj: Dict[str, Any]) -> str:

    return f"data: {json.dumps(obj, ensure_ascii=False)}\n\n"
