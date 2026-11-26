from __future__ import annotations

from .features.interview.architect import Architect
from .features.runs.orchestrator import build_orchestrator
from .features.runs.resilience import Resilient
from .runtimes.hermes import build_runtime

RUNTIME = Resilient(build_runtime())
ORCHESTRATOR = build_orchestrator(RUNTIME)
ARCHITECT = Architect(RUNTIME)
