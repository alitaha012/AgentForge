"""A Dify knowledge base as a connector.

Dify turns documents into a searchable knowledge base (chunks, embeddings,
reranking). This connector gives agents one read-only tool, `search`, that
asks such a knowledge base for the passages that best match a question and
returns them with the document name and score, so an agent can answer from
the company's own material and say where the answer came from.

A knowledge base is addressed by the API address plus its id, kept together
as one URL, `<api address>/datasets/<id>`, so the connector needs no extra
storage. The key is a Dify *knowledge-base* API key (not an app key). As with
every connector, the address goes through the checked, address-pinned client
and the results reach the model fenced as data.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List

from .client import McpError
from .dify import MAX_TEXT, _request

DATASET_RE = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
_IN_URL = re.compile(r"/datasets/([0-9a-fA-F-]{36})/?$")
MAX_QUERY = 250          # Dify's own limit
DEFAULT_TOP = 4
MAX_TOP = 10
MAX_CHUNK = 1500
SCHEMA = {
    "type": "object",
    "properties": {
        "query": {"type": "string",
                  "description": "What to look for, in a short sentence (up to 250 characters)."},
        "top_k": {"type": "integer",
                  "description": "How many passages to return (1 to 10, default 4)."},
    },
    "required": ["query"],
}


def compose_url(base: str, dataset_id: str) -> str:
    """The stored address: the API address plus the knowledge base id."""
    dataset_id = (dataset_id or "").strip()
    if not DATASET_RE.match(dataset_id):
        raise ValueError("The knowledge base id looks like "
                         "xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx.")
    base = (base or "").strip().rstrip("/")
    m = re.search(r"/datasets/[^/]*$", base)
    if m:
        base = base[:m.start()]
    return f"{base}/datasets/{dataset_id}"


def has_dataset(url: str) -> bool:
    return bool(_IN_URL.search((url or "").strip()))


_CODES = {
    "dataset_not_initialized": "That knowledge base is still being indexed; try again shortly.",
    "provider_not_initialize": "Dify has no working model provider for this knowledge base.",
    "provider_quota_exceeded": "The model provider's quota is used up in Dify.",
    "model_currently_not_support": "The knowledge base's model is not available in Dify.",
    "completion_request_error": "Dify could not run the search (model request failed).",
}


def _fail(status: int, body: Dict[str, Any]) -> McpError:
    if status in (401, 403):
        return McpError("Dify refused the knowledge-base key (HTTP %d). Use a "
                        "knowledge-base API key, not an app key, and check that "
                        "API access is on for this knowledge base." % status)
    code = str(body.get("code") or "")
    if code in _CODES:
        return McpError(_CODES[code])
    if status == 404:
        return McpError("Dify has no such knowledge base. Check its id and that "
                        "the API address ends in /v1.")
    if status == 429:
        return McpError("Dify is limiting requests to this knowledge base; try again shortly.")
    msg = str(body.get("message") or body.get("error") or "").strip()[:200]
    return McpError(f"Dify answered HTTP {status}" + (f": {msg}" if msg else "."))


def _retrieve(server: Dict[str, Any], query: str) -> List[Dict[str, Any]]:
    # No retrieval_model is sent, so the knowledge base's own settings
    # (search method, reranking, threshold) apply, as configured in Dify.
    status, out = _request(server, "POST", "/retrieve", {"query": query})
    if status != 200:
        raise _fail(status, out)
    recs = out.get("records")
    return [r for r in recs if isinstance(r, dict)] if isinstance(recs, list) else []


def refresh_tools(server: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Check the address, id and key with one small search, then offer `search`."""
    _retrieve(server, "test")
    what = server.get("name") or "the knowledge base"
    return [{"name": "search", "schema": SCHEMA, "read_only": True,
             "description": (f"Search the Dify knowledge base '{what}' and get the "
                             "best matching passages with their document names.")}]


def _format(records: List[Dict[str, Any]], top_k: int) -> str:
    parts: List[str] = []
    for i, r in enumerate(records[:top_k], 1):
        seg = r.get("segment") if isinstance(r.get("segment"), dict) else {}
        doc = seg.get("document") if isinstance(seg.get("document"), dict) else {}
        name = str(doc.get("name") or "unknown document")[:120]
        content = str(seg.get("content") or "").strip()
        if seg.get("answer"):
            content += "\nAnswer: " + str(seg["answer"]).strip()
        score = r.get("score")
        tag = f" (score {score:.2f})" if isinstance(score, (int, float)) else ""
        parts.append(f"[{i}] {name}{tag}\n{content[:MAX_CHUNK]}")
    return "\n\n".join(parts)[:MAX_TEXT]


def call(server: Dict[str, Any], args: Dict[str, Any]) -> str:
    query = str(args.get("query") or "").strip()
    if not query:
        raise McpError("search needs a query.")
    if len(query) > MAX_QUERY:
        raise McpError(f"Keep the query under {MAX_QUERY} characters.")
    try:
        top_k = int(args.get("top_k") or DEFAULT_TOP)
    except (TypeError, ValueError):
        top_k = DEFAULT_TOP
    top_k = max(1, min(top_k, MAX_TOP))
    text = _format(_retrieve(server, query), top_k)
    return text or "No matching passages in the knowledge base."
