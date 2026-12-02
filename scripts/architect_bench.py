"""Time the Architect's first reply on this machine, split by cause.

    python scripts/architect_bench.py            # reasoning low,medium
    python scripts/architect_bench.py --reasoning low,medium,high --runs 2

Step 1 sends a one-word prompt through the same runtime the build chat
uses. That is the floor: starting Hermes, reaching the model, nothing else.
Step 2 sends "Hello" through the real Architect (full system prompt) at each
reasoning level. The gap between the two is what the prompt and the thinking
cost. Reads your .env, so it measures the setup the app really runs.
"""
from __future__ import annotations

import argparse
import os
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--reasoning", default="low,medium")
    ap.add_argument("--runs", type=int, default=2)
    ap.add_argument("--owner", default="",
                    help="your AgentForge username: the app runs each user's "
                         "chat in their own Hermes profile, which is made on "
                         "the first message")
    a = ap.parse_args()

    import backend.config as _config  # noqa: F401  (importing it loads .env)
    from backend.container import ARCHITECT, RUNTIME
    from backend.features.interview import architect as arch

    print("runtime:", getattr(RUNTIME, "name", type(RUNTIME).__name__))
    prompt_chars = len(arch.system_prompt(full_catalogue=False))
    print(f"system prompt while gathering: {prompt_chars} characters")

    if a.owner:
        from backend.runtimes import profiles
        print("profile state before:", profiles.status(a.owner))
        t = time.perf_counter()
        ARCHITECT.turn([], "Hello", a.owner)
        print(f"first message as {a.owner} (includes making the profile "
              f"if it did not exist): {time.perf_counter() - t:.1f} s")

    floor = []
    for _ in range(a.runs):
        t = time.perf_counter()
        RUNTIME.chat([{"role": "user", "content": "Reply with the single word ok."}],
                     role="interview", stage="interview", reasoning="low",
                     max_tokens=20,
                     profile=(profiles.for_role(a.owner, "interview") or "")
                     if a.owner else "")
        floor.append(time.perf_counter() - t)
    print(f"floor (one-word prompt): {[round(x, 1) for x in floor]} s")

    for level in a.reasoning.split(","):
        arch.ASK_REASONING = level.strip()
        runs = []
        for _ in range(a.runs):
            t = time.perf_counter()
            ARCHITECT.turn([], "Hello, how are you? What is your role", a.owner)
            runs.append(time.perf_counter() - t)
        print(f"greeting at reasoning={level}: {[round(x, 1) for x in runs]} s "
              f"(median {statistics.median(runs):.1f} s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
