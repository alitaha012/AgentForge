"""Composition root: the long-lived objects, built once.

The runtime (how we talk to Hermes), the orchestrator (how a team's turn is
run) and the architect (the interview) are each expensive to construct and
stateful, so they are created here and imported by the features that need
them. Keeping the wiring in one module is also what makes the features
swappable: a test can replace RUNTIME here and every feature follows.
"""
from __future__ import annotations

from .features.interview.architect import Architect
from .features.runs.orchestrator import build_orchestrator
from .runtimes.hermes import build_runtime

RUNTIME = build_runtime()
ORCHESTRATOR = build_orchestrator(RUNTIME)
ARCHITECT = Architect(RUNTIME)
