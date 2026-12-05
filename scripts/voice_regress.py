"""Speech regression check: run the recorded clips and compare with the saved baseline.

    .venv\\Scripts\\python.exe scripts/voice_regress.py            # compare, exit 1 on regression
    .venv\\Scripts\\python.exe scripts/voice_regress.py --update   # save today's result as the baseline

Uses the model, device and hotwords from .env (what the server would use) and the
clips in tests/voice_clips. The baseline is tests/voice_clips/baseline.json (numbers only).

A regression is reported when
  * word error rate is worse by at least 0.02 AND the 95 % bootstrap interval of the
    per-clip difference is entirely above zero (19 clips are few: one lucky or unlucky clip
    must not decide), or
  * the median whisper time per clip is more than 20 % and 0.1 s slower on the same device.
"""
from __future__ import annotations

import argparse
import json
import os
import random
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

CLIPS = ROOT / "tests" / "voice_clips"
BASELINE = CLIPS / "baseline.json"
MIN_WER_RISE = 0.02
MAX_SLOWER = 0.20
MIN_SLOWER_S = 0.10


def kind_of(clip: str) -> str:
    for prefix, name in (("noisy", "noisy"), ("pause", "pause"), ("long", "long"),
                         ("ar", "arabic"), ("mx", "mixed"), ("en", "english")):
        if clip.startswith(prefix):
            return name
    return "other"


def summarise(rows: list, meta: dict) -> dict:
    kinds: dict = {}
    for r in rows:
        kinds.setdefault(kind_of(r["clip"]), []).append(r["wer"])
    return {
        **meta,
        "clips": {r["clip"]: {"wer": r["wer"], "cer": r["cer"], "infer_s": r["infer_s"]}
                  for r in rows},
        "wer": round(statistics.mean(r["wer"] for r in rows), 4),
        "cer": round(statistics.mean(r["cer"] for r in rows), 4),
        "wer_by_kind": {k: round(statistics.mean(v), 4) for k, v in sorted(kinds.items())},
        "median_infer_s": round(statistics.median(r["infer_s"] for r in rows), 3),
    }


def bootstrap_ci(diffs: list, n: int = 4000, seed: int = 7) -> tuple:
    """95 % interval of the mean of per-clip differences."""
    rng = random.Random(seed)
    means = sorted(statistics.mean(rng.choice(diffs) for _ in diffs) for _ in range(n))
    return means[int(0.025 * n)], means[int(0.975 * n) - 1]


def compare(base: dict, cur: dict) -> dict:
    """Pure comparison; returns {'failures': [...], 'warnings': [...], 'notes': [...]}."""
    out = {"failures": [], "warnings": [], "notes": []}
    shared = sorted(set(base["clips"]) & set(cur["clips"]))
    if not shared:
        out["failures"].append("no clip is in both the baseline and this run")
        return out
    missing = sorted(set(base["clips"]) - set(cur["clips"]))
    if missing:
        out["warnings"].append(f"clips in the baseline but not in this run: {', '.join(missing)}")
    diffs = [cur["clips"][c]["wer"] - base["clips"][c]["wer"] for c in shared]
    mean = statistics.mean(diffs)
    lo, hi = bootstrap_ci(diffs)
    out["notes"].append(f"WER {statistics.mean(base['clips'][c]['wer'] for c in shared):.3f} -> "
                        f"{statistics.mean(cur['clips'][c]['wer'] for c in shared):.3f} "
                        f"(change {mean:+.3f}, 95% interval {lo:+.3f}..{hi:+.3f}, {len(shared)} clips)")
    if mean >= MIN_WER_RISE and lo > 0:
        out["failures"].append(f"word error rate is worse by {mean:+.3f} and the interval "
                               f"{lo:+.3f}..{hi:+.3f} is above zero")
    elif mean >= MIN_WER_RISE:
        out["warnings"].append(f"word error rate rose by {mean:+.3f} but the interval "
                               f"{lo:+.3f}..{hi:+.3f} includes zero: could be chance")
    for kind, b in base.get("wer_by_kind", {}).items():
        c = cur.get("wer_by_kind", {}).get(kind)
        if c is not None and c - b >= 0.10:
            out["warnings"].append(f"{kind} clips: WER {b:.2f} -> {c:.2f}")
    if base.get("device") == cur.get("device") and base.get("model") == cur.get("model"):
        b, c = base["median_infer_s"], cur["median_infer_s"]
        out["notes"].append(f"median whisper time {b:.3f}s -> {c:.3f}s")
        if c > b * (1 + MAX_SLOWER) and c - b > MIN_SLOWER_S:
            out["failures"].append(f"median whisper time rose from {b:.3f}s to {c:.3f}s "
                                   f"(more than {int(MAX_SLOWER * 100)} %)")
    else:
        out["notes"].append(f"model/device differ ({base.get('model')} on {base.get('device')} "
                            f"vs {cur.get('model')} on {cur.get('device')}): latency not compared")
    return out


def run_clips() -> dict:
    import voice_bench
    from backend.features.voice import service
    try:
        from dotenv import load_dotenv
        load_dotenv(ROOT / ".env")
    except Exception:
        pass
    model = os.getenv("AGENTFORGE_WHISPER_MODEL", "base").strip() or "base"
    hot = os.getenv("AGENTFORGE_WHISPER_HOTWORDS", "")
    beam = int(os.getenv("AGENTFORGE_WHISPER_BEAM", "5") or 5)
    rows = voice_bench.bench_stt([model], os.getenv("AGENTFORGE_WHISPER_DEVICE", "auto"),
                                 beam, str(CLIPS), hot)
    meta = {"model": model, "device": service.runtime()["device"], "hotwords": hot,
            "beam": beam, "date": time.strftime("%Y-%m-%d")}
    return summarise(rows, meta)


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--update", action="store_true", help="save this run as the new baseline")
    ap.add_argument("--current", help="compare this saved result instead of running the clips")
    a = ap.parse_args()
    cur = json.loads(Path(a.current).read_text("utf8")) if a.current else run_clips()
    if a.update or not BASELINE.is_file():
        BASELINE.write_text(json.dumps(cur, ensure_ascii=False, indent=1), "utf8")
        print(f"baseline saved: {BASELINE} (WER {cur['wer']}, CER {cur['cer']}, "
              f"median {cur['median_infer_s']}s on {cur['device']})")
        return 0
    res = compare(json.loads(BASELINE.read_text("utf8")), cur)
    for n in res["notes"]:
        print("  " + n)
    for w in res["warnings"]:
        print("  WARNING: " + w)
    for f in res["failures"]:
        print("  FAIL: " + f)
    print("REGRESSION" if res["failures"] else "ok: no regression against the baseline")
    return 1 if res["failures"] else 0


if __name__ == "__main__":
    sys.exit(main())
