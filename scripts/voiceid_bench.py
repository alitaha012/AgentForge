"""Measure how well Voice ID tells people apart, with the real model.

It needs the speaker model (it downloads on first use of Voice ID) and one
multi-speaker Piper voice such as en_US-libritts_r-medium:

    .venv\\Scripts\\python.exe -m pip install -r requirements/voice.txt
    .venv\\Scripts\\python.exe scripts/voiceid_bench.py --voice path/to/en_US-libritts_r-medium.onnx

(use the python of the virtual environment AgentForge runs in, not the system
one; the voice file and its .onnx.json sit side by side, and the voices already
in voices/ are single-speaker, so they cannot be used here)

Each synthetic person enrols with five clips, then is tested with their own
voice (should match) and with other people's voices (should not), cut to
different lengths and with noise added. It goes through the same
speaker.verify() the server uses, so the numbers include the clip checks and
the "short" band. Synthetic voices are easier to tell apart than real people,
so read the numbers as an upper bound and check on your own voice with the
"Test it" step in the Voice ID dialog.

Writes a markdown table to stdout and, with --json FILE, the raw numbers.
"""
from __future__ import annotations

import argparse
import json
import random
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

try:
    import numpy as np  # noqa: E402
    from backend.features.voice import speaker  # noqa: E402
except ImportError as e:
    sys.exit(f"Missing package ({e.name}). Run this with the project's own python, "
             "for example .venv\\Scripts\\python.exe scripts/voiceid_bench.py ..., "
             "after pip install -r requirements/voice.txt")

RATE = 16000
ENROL = [
    "Hey builder, open the dashboard and show me the running tasks.",
    "Please ask the marketing team to prepare a short plan for the new menu.",
    "I would like you to review the latest report from the research team.",
    "Can you summarise the three biggest risks for me today.",
    "Stop there for now, and tell me what is still waiting.",
]
TESTS = [
    "Let start build, and make a team that answers customer emails every morning before nine.",
    "What did the finance agent find in last month's invoices, and is anything still waiting for me?",
    "Add a researcher to the team, and ask it to compare the three cheapest suppliers for packaging.",
]
LENGTHS = [0.8, 1.5, 3.0]


def say(voice, sid: int, text: str):
    from piper import SynthesisConfig
    cfg = SynthesisConfig(speaker_id=sid)
    out = np.concatenate([c.audio_float_array for c in voice.synthesize(text, syn_config=cfg)])
    n = int(len(out) * RATE / voice.config.sample_rate)
    return np.interp(np.linspace(0, len(out) - 1, n), np.arange(len(out)), out).astype(np.float32)


def with_noise(x, snr_db: float, rng):
    sig = float(np.sqrt(np.mean(x ** 2))) or 1e-6
    noise = rng.standard_normal(len(x)).astype(np.float32)
    noise *= sig / (10 ** (snr_db / 20)) / (float(np.sqrt(np.mean(noise ** 2))) or 1.0)
    return np.clip(x + noise, -1, 1)


def pct(n: int, d: int) -> str:
    return f"{100.0 * n / d:.1f}%" if d else "-"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--voice", required=True, help="a multi-speaker Piper .onnx voice")
    ap.add_argument("--speakers", type=int, default=30)
    ap.add_argument("--impostors", type=int, default=4, help="other people tried against each person")
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--json", default="", help="also write the raw numbers here")
    a = ap.parse_args()

    if not speaker.available():
        sys.exit("sherpa-onnx is not installed. Run: .venv\\Scripts\\python.exe -m pip "
                 "install -r requirements/voice.txt")
    if not speaker.model_ready():
        print("downloading the speaker model once (about 40 MB)...", file=sys.stderr)
        try:
            speaker.ensure_model()
        except Exception as e:
            sys.exit(f"Could not download the speaker model: {e}")
    if not Path(a.voice).is_file():
        sys.exit(f"No voice file at {a.voice}. Give the real path of en_US-libritts_r-medium.onnx.")
    from piper import PiperVoice
    voice = PiperVoice.load(a.voice)
    total = voice.config.num_speakers
    if total < 2:
        sys.exit("That voice has one speaker; use a multi-speaker voice such as libritts_r.")
    rng = random.Random(a.seed)
    nrng = np.random.default_rng(a.seed)
    ids = rng.sample(range(total), min(a.speakers, total))
    print(f"synthesising {len(ids)} people...", file=sys.stderr)

    people = {}
    for sid in ids:
        enrol = [say(voice, sid, t) for t in ENROL]
        tests = [say(voice, sid, t) for t in TESTS]
        people[sid] = {"vectors": [speaker.embed(c) for c in enrol], "tests": tests}

    def crop(x, secs):
        return x[: int(secs * RATE)]

    levels = list(speaker.THRESHOLDS)
    # results[length or "snr"][level] -> counts
    def blank():
        return {l: {"g": 0, "g_ok": 0, "g_short": 0, "i": 0, "i_bad": 0} for l in levels}
    table = {f"{L:g} s": blank() for L in LENGTHS}
    table.update({"1.5 s at 20 dB": blank(), "1.5 s at 10 dB": blank()})
    times = []

    scores = {k: {"g": [], "i": []} for k in table}

    def trial(key, pcm, vectors, genuine):
        # One embedding per turn, like the server; the level only moves the bar.
        t0 = time.perf_counter()
        r = speaker.verify(pcm, vectors, "normal")
        times.append((time.perf_counter() - t0) * 1000)
        scores[key]["g" if genuine else "i"].append(r["score"] if r["band"] != "short" else 0.0)
        for lv in levels:
            hit = r["band"] != "short" and speaker.decide(r["score"], lv)["match"]
            cell = table[key][lv]
            if genuine:
                cell["g"] += 1
                cell["g_ok"] += bool(hit)
                cell["g_short"] += r["band"] == "short"
            else:
                cell["i"] += 1
                cell["i_bad"] += bool(hit)

    print("scoring...", file=sys.stderr)
    for sid, me in people.items():
        others = rng.sample([s for s in ids if s != sid], min(a.impostors, len(ids) - 1))
        for k, t in enumerate(me["tests"]):
            for L in LENGTHS:
                trial(f"{L:g} s", crop(t, L), me["vectors"], True)
            for snr in (20, 10):
                trial(f"1.5 s at {snr} dB", with_noise(crop(t, 1.5), snr, nrng), me["vectors"], True)
            for o in others:
                x = people[o]["tests"][k]
                for L in LENGTHS:
                    trial(f"{L:g} s", crop(x, L), me["vectors"], False)
                for snr in (20, 10):
                    trial(f"1.5 s at {snr} dB", with_noise(crop(x, 1.5), snr, nrng), me["vectors"], False)

    print(f"\nVoice ID benchmark: {len(ids)} synthetic people, model {speaker.model_name()}\n")
    print("| clip | level (needs) | own voice rejected | other voice accepted | genuine trials | impostor trials |")
    print("|---|---|---|---|---|---|")
    for key, cells in table.items():
        for lv in levels:
            c = cells[lv]
            rej = c["g"] - c["g_ok"]
            print(f"| {key} | {lv} ({speaker.THRESHOLDS[lv]}) | {pct(rej, c['g'])} | "
                  f"{pct(c['i_bad'], c['i'])} | {c['g']} | {c['i']} |")
    print("\nWhere the bar could sit (own voice rejected / other voice accepted):\n")
    bars = [0.45, 0.50, 0.55, 0.60, 0.65, 0.70, 0.75]
    print("| clip | " + " | ".join(f"{b:.2f}" for b in bars) + " |")
    print("|---|" + "---|" * len(bars))
    for key, sc in scores.items():
        cells = []
        for b in bars:
            frr = sum(x < b for x in sc["g"]) / max(len(sc["g"]), 1)
            far = sum(x >= b for x in sc["i"]) / max(len(sc["i"]), 1)
            cells.append(f"{100 * frr:.0f}% / {100 * far:.1f}%")
        print(f"| {key} | " + " | ".join(cells) + " |")
    per_turn = 1
    ms = sorted(times)
    print(f"\nLatency per spoken turn (one check, CPU): median {statistics.median(ms):.0f} ms, "
          f"p95 {ms[int(len(ms) * 0.95) - 1]:.0f} ms, over {len(ms) // per_turn} turns.")
    if a.json:
        Path(a.json).write_text(json.dumps({"people": len(ids), "table": table,
                                            "scores": scores, "latency_ms": {"median": statistics.median(ms),
                                                           "p95": ms[int(len(ms) * 0.95) - 1]}}, indent=1))


if __name__ == "__main__":
    main()
