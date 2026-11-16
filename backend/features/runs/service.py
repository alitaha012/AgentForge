"""Running a team's turn and streaming what happens, event by event."""
from __future__ import annotations

from fastapi.responses import StreamingResponse

from ...container import ORCHESTRATOR, RUNTIME
from ...core.errors import runtime_hint
from ...core.sse import HEADERS, MEDIA_TYPE, sse
from ...integrations import mirror
from ..teams.schema import TeamSpec
from . import repository


def stream_run(spec: TeamSpec, message: str, user: dict, run_id: str,
               team_name: str, note: str = "") -> StreamingResponse:
    """Hand the browser a live trace instead of a long silence.

    Every event is written to the database as it passes, so a run that is
    interrupted — the tab closed, the connection dropped — can still be read
    back in full afterwards, and a failed one can be resumed.
    """
    owner = user["username"]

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
            mirror.run_finished(owner, team_name, run_id, message, answer,
                                repository.get_trace(run_id))
            yield sse({"kind": "run_finished", "run_id": run_id})

    return StreamingResponse(gen(), media_type=MEDIA_TYPE, headers=HEADERS)
