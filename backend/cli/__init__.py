"""AgentForge command line.

A thin client over the same HTTP API the web page uses, so everything it can
do is checked by the same sign-in, ownership and approval rules. It needs no
extra packages (Click already ships with uvicorn) and talks to a running
server:

    python -m backend.cli login
    python -m backend.cli teams list
    python -m backend.cli run my_team "Brief me on today"
    python -m backend.cli approvals list
    python -m backend.cli runs watch <run-id>

The server defaults to http://127.0.0.1:8000; change it with --server or the
AGENTFORGE_URL variable. The session is kept in ~/.agentforge/session.json
(override the folder with AGENTFORGE_HOME).
"""

from __future__ import annotations

from .core import cli
# Importing each module registers its commands on the shared `cli` group.
from . import (account, teams, agents, runs, memory, models, channels,
               integrations, voice, audit, approvals, camera)

def main() -> None:
    cli(prog_name="agentforge")

__all__ = ["cli", "main"]
