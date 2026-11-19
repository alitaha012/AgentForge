from __future__ import annotations

from fastapi.responses import StreamingResponse

from ...container import ORCHESTRATOR, RUNTIME
from ...core.errors import runtime_hint
from ...core.sse import HEADERS, MEDIA_TYPE, sse
from ..teams.schema import TeamSpec
from ..workspace import jail
from . import repository


def stream_run(spec: TeamSpec, message: str, user: dict, run_id: str,
               team_name: str, note: str = "") -> StreamingResponse:
    owner = user["username"]

    def _snapshot() -> dict:
        try:
            root = jail.ensure(owner, team_name)
            return {p.name: (p.stat().st_size, p.stat().st_mtime)
                    for p in root.iterdir() if p.is_file()}
        except OSError:
            return {}

    before = _snapshot()

    def gen():
        if hasattr(RUNTIME, "begin_run"):
            RUNTIME.begin_run()
        yield sse({"kind": "run_started", "run_id": run_id})
        if note:
            yield sse({"kind": "resumed", "agent": "system", "text": note})
        answer = ""
        try:
            for ev in ORCHESTRATOR.run(spec, message, owner=owner,
                                       run_id=run_id):
                repository.add_trace(run_id, ev.get("agent", ""),
                                     ev.get("kind", ""),
                                     ev.get("text", "")[:4000])
                if ev.get("kind") == "agent_result":
                    repository.bump_run_agents(run_id)
                if ev.get("kind") == "final":
                    answer = ev.get("text", "")
                yield sse(ev)
        except Exception as e:
            failed = runtime_hint(e)
            repository.add_trace(run_id, "system", "error", failed)
            yield sse({"kind": "error", "agent": "system", "text": failed})
        finally:
            repository.finish_run(run_id, answer)
            after = _snapshot()
            produced = sorted(n for n, meta in after.items()
                              if before.get(n) != meta)
            if produced:
                yield sse({"kind": "files_produced", "agent": "system",
                           "text": ", ".join(produced),
                           "files": produced})
            yield sse({"kind": "run_finished", "run_id": run_id})

    return StreamingResponse(gen(), media_type=MEDIA_TYPE, headers=HEADERS)
