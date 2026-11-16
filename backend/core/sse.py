"""Server-sent events: the wire format the run view listens on."""
from __future__ import annotations

import json
from typing import Any, Dict

MEDIA_TYPE = "text/event-stream"

# A proxy that buffers a stream turns a live trace into one lump at the end.
HEADERS = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}


def sse(obj: Dict[str, Any]) -> str:
    """One event, framed for EventSource."""
    return f"data: {json.dumps(obj, ensure_ascii=False)}\n\n"
