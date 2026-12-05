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

def project_python() -> str | None:
    """The project's own virtual environment, which has fastapi, pydantic and the voice packages."""
    for rel in (("Scripts/python.exe",) if sys.platform == "win32" else ("bin/python",)):
        p = ROOT / ".venv" / rel
        if p.is_file():
            return str(p)
    return None


def run(cmd: list[str]) -> tuple[bool, int, int, float, str]:
    start = time.time()
    done = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True,
                          encoding="utf-8", errors="replace")
    found = COUNTS.findall(done.stdout)
    passed, failed = (int(found[-1][0]), int(found[-1][1])) if found else (0, 0)
    why = ""
    if done.returncode != 0 and not found:
        # it never got as far as running checks: show the real reason
        lines = [l for l in (done.stderr or done.stdout or "").splitlines() if l.strip()]
        why = next((l.strip() for l in reversed(lines)
                    if "Error" in l or "Cannot find" in l or "No module" in l),
                   lines[-1].strip() if lines else "no output")
    return done.returncode == 0, passed, failed, time.time() - start, why

def main(argv: list[str]) -> int:
    full = "--full" in argv
    jobs = files(full, [a for a in argv if not a.startswith("--")])
    if not jobs:
        print("No test file matches.")
        return 1
    # Python tests need the project's packages: use .venv even when started with another python.
    venv = project_python()
    if venv:
        jobs = [[venv if c[0] == sys.executable else c[0], *c[1:]] for c in jobs]
    total_pass = total_fail = 0
    broken = []
    reasons = {}
    for cmd in jobs:
        name = Path(cmd[1]).name
        ok, passed, failed, secs, why = run(cmd)
        if why:
            reasons[name] = why
        total_pass += passed
        total_fail += failed
        mark = "ok  " if ok else "FAIL"
        print(f"{mark} {name:<34} {passed:>5} passed {failed:>3} failed {secs:>6.1f}s")
        if not ok:
            broken.append(name)
    print(f"\n{len(jobs) - len(broken)} of {len(jobs)} files ok, {total_pass} checks passed, {total_fail} failed")
    if broken:
        print("Failing files: " + ", ".join(broken))
    causes = sorted(set(reasons.values()))
    if causes:
        print("\nWhy files failed before running any check:")
        for c in causes:
            print(f"  {c[:200]}  ({sum(1 for v in reasons.values() if v == c)} files)")
        if any("jsdom" in c for c in causes):
            print("  -> the browser tests need jsdom: run `npm install` in the project folder once.")
        if any("No module" in c for c in causes):
            print("  -> run with the project's python: .venv\\Scripts\\python.exe tests/run_all.py")
    return 1 if broken else 0

if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
