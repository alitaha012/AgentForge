
from __future__ import annotations

from .features.interview.architect import Architect
from .features.runs.orchestrator import build_orchestrator
from .runtimes.hermes import build_runtime

RUNTIME = build_runtime()
ORCHESTRATOR = build_orchestrator(RUNTIME)
ARCHITECT = Architect(RUNTIME)
