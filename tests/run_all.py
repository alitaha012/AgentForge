"""Run every test file and print one summary.

    python tests/run_all.py            frontend (node) and the small Python tests
    python tests/run_all.py --full     also tests/full_test.py (a few minutes)
    python tests/run_all.py camera     only files whose name contains "camera"

Exit code is 1 if any file fails.
"""
from __future__ import annotations

import re
import subprocess
import sys
import time
from pathlib import Path

TESTS = Path(__file__).resolve().parent
ROOT = TESTS.parent
COUNTS = re.compile(r"(\d+) passed,? (\d+) failed")

def files(full: bool, words: list[str]) -> list[list[str]]:
    jobs = [["node", str(p)] for p in sorted(TESTS.glob("frontend_*.mjs"))]
    jobs += [[sys.executable, str(p)] for p in sorted(TESTS.glob("*_test.py")) if p.name != "full_test.py"]
    if full:
        jobs.append([sys.executable, str(TESTS / "full_test.py")])
    if words:
        jobs = [j for j in jobs if any(w in Path(j[1]).name for w in words)]
    return jobs

def run(cmd: list[str]) -> tuple[bool, int, int, float]:
    start = time.time()
    done = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
    found = COUNTS.findall(done.stdout)
    passed, failed = (int(found[-1][0]), int(found[-1][1])) if found else (0, 0)
    return done.returncode == 0, passed, failed, time.time() - start

def main(argv: list[str]) -> int:
    full = "--full" in argv
    jobs = files(full, [a for a in argv if not a.startswith("--")])
    if not jobs:
        print("No test file matches.")
        return 1
    total_pass = total_fail = 0
    broken = []
    for cmd in jobs:
        name = Path(cmd[1]).name
        ok, passed, failed, secs = run(cmd)
        total_pass += passed
        total_fail += failed
        mark = "ok  " if ok else "FAIL"
        print(f"{mark} {name:<34} {passed:>5} passed {failed:>3} failed {secs:>6.1f}s")
        if not ok:
            broken.append(name)
    print(f"\n{len(jobs) - len(broken)} of {len(jobs)} files ok, {total_pass} checks passed, {total_fail} failed")
    if broken:
        print("Failing files: " + ", ".join(broken))
    return 1 if broken else 0

if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
