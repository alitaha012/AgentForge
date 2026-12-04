"""Record GPU and RAM use with everything running, and say what still fits.

Start AgentForge (whisper + Piper loaded) and, if you use one, the local
model in Ollama, make one voice turn, then run:

    .venv\\Scripts\\python.exe scripts/vram_budget.py
    .venv\\Scripts\\python.exe scripts/vram_budget.py --need-mb 9000   # e.g. qwen2.5:14b

Prints total/used/free VRAM, which processes hold it, RAM, and whether a model
of --need-mb would fit next to what is loaded now.
"""
from __future__ import annotations

import argparse
import shutil
import subprocess


def smi(args: list[str]) -> list[list[str]]:
    exe = shutil.which("nvidia-smi")
    if not exe:
        return []
    p = subprocess.run([exe, *args, "--format=csv,noheader,nounits"],
                       capture_output=True, text=True, timeout=20)
    return [[c.strip() for c in line.split(",")] for line in p.stdout.splitlines() if line.strip()]


def ram() -> tuple[float, float] | None:
    try:
        import psutil
        m = psutil.virtual_memory()
        return m.used / 2**30, m.total / 2**30
    except Exception:
        return None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--need-mb", type=int, default=0, help="VRAM a model you want to add needs")
    ap.add_argument("--headroom-mb", type=int, default=500, help="keep this much free")
    a = ap.parse_args()

    gpu = smi(["--query-gpu=name,memory.total,memory.used,memory.free"])
    if not gpu:
        print("nvidia-smi not found or no NVIDIA GPU: nothing to measure.")
        return 1
    def mb(x: str) -> int:
        try:
            return int(float(x))
        except ValueError:
            return -1
    name, total, used, free = gpu[0][0], mb(gpu[0][1]), mb(gpu[0][2]), mb(gpu[0][3])
    if used <= 0 < total and free >= 0:
        used = total - free          # some Windows drivers report 0 for used
    print(f"GPU {name}: total {total} MiB, used {used} MiB, free {free} MiB")
    apps = smi(["--query-compute-apps=pid,process_name,used_memory"])
    if apps:
        print("\nVRAM by process (MiB):")
        for pid, proc, mb in sorted(apps, key=lambda r: -int(float(r[2]) if r[2].replace('.', '').isdigit() else 0)):
            print(f"  {mb:>7}  pid {pid:<7} {proc}")
    else:
        print("\n(no per-process list: on Windows WDDM nvidia-smi often hides it; use Task Manager > GPU memory per process)")
    r = ram()
    if r:
        print(f"\nRAM: {r[0]:.1f} GiB used of {r[1]:.1f} GiB")
    if a.need_mb:
        room = free - a.headroom_mb
        verdict = "FITS" if a.need_mb <= room else "DOES NOT FIT"
        print(f"\nA model needing {a.need_mb} MiB: {verdict} "
              f"(free {free} MiB, keeping {a.headroom_mb} MiB headroom -> {room} MiB usable)")
        if a.need_mb > room:
            print("Options: smaller/quantised model, AGENTFORGE_WHISPER_MODEL=small, "
                  "or AGENTFORGE_WHISPER_IDLE_MIN=5 so whisper leaves the GPU when idle.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
