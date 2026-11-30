from __future__ import annotations

from typing import Optional

from fastapi.responses import StreamingResponse

from ...container import ORCHESTRATOR, RUNTIME
from ...core.errors import runtime_hint
from ...core.sse import HEADERS, MEDIA_TYPE, sse
from ...runtimes.hermes import RunCancelled, drain_usage
from ..teams.schema import TeamSpec
from ..tools.registry import clear_notes
from ..workspace import jail
from . import limits, resilience
from . import repository


def stream_run(spec: TeamSpec, message: str, user: dict, run_id: str,
               team_name: str, note: str = "",
               history: Optional[list] = None,
               context: str = "") -> StreamingResponse:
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
        cancelled = False
        try:
            for ev in ORCHESTRATOR.run(spec, message, owner=owner,
                                       run_id=run_id, history=history,
                                       context=context):
                # The approval heartbeat only keeps the connection alive;
                # it is not a step worth keeping in the trace.
                if ev.get("kind") != "approval_waiting":
                    repository.add_trace(run_id, ev.get("agent", ""),
                                         ev.get("kind", ""),
                                         ev.get("text", "")[:4000])
                if ev.get("kind") == "agent_result":
                    repository.bump_run_agents(run_id)
                if ev.get("kind") == "final":
                    answer = ev.get("text", "")
                if ev.get("kind") == "cancelled":
                    cancelled = True
                yield sse(ev)
        except RunCancelled:
            cancelled = True
            repository.add_trace(run_id, "system", "cancelled",
                                 "Run cancelled.")
            yield sse({"kind": "cancelled", "agent": "system",
                       "text": "Run cancelled."})
        except Exception as e:
            failed = runtime_hint(e)
            repository.add_trace(run_id, "system", "error", failed)
            yield sse({"kind": "error", "agent": "system", "text": failed})
        finally:
            repository.finish_run(run_id, answer,
                                  status="cancelled" if cancelled else "")
            # Free this run's save_note()/read_notes() scratch data now,
            # rather than leaving it for registry.py's own LRU backstop --
            # this run_id is never coming back once we're here.
            clear_notes(run_id)
            resilience.end(run_id)
            # The hermes CLI reports real token/cost figures per call, but
            # they're only accumulated in-memory (runtimes.hermes._USAGE)
            # keyed by run_id -- drain that registry once the run is over
            # and persist the totals onto the run row.
            budget = limits.finish(run_id)
            if budget and budget.reason:
                repository.set_stop_reason(run_id, budget.reason)
                yield sse({"kind": "limit", "agent": "system",
                           "text": limits.stop_text(budget.reason)})
            usage = drain_usage(run_id)
            if usage:
                repository.add_run_usage(run_id, usage)
                yield sse({"kind": "usage", "agent": "system",
                           "text": (f"{int(usage.get('input_tokens', 0))} in / "
                                    f"{int(usage.get('output_tokens', 0))} out tokens"),
                           "usage": usage})
            # Tell the team's delivery URL (if it has one) that the run
            # ended. Runs on its own thread, after the totals are saved so
            # the payload carries real cost figures, and never raises: a
            # dead receiver must not touch the run's own stream.
            try:
                from . import delivery
                delivery.deliver_in_background(run_id)
            except Exception:
                pass
            after = _snapshot()
            produced = sorted(n for n, meta in after.items()
                              if before.get(n) != meta)
            if produced:
                yield sse({"kind": "files_produced", "agent": "system",
                           "text": ", ".join(produced),
                           "files": produced})
            yield sse({"kind": "run_finished", "run_id": run_id})

    return StreamingResponse(gen(), media_type=MEDIA_TYPE, headers=HEADERS)
