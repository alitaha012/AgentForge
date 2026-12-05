"""The regression gate: it must catch real slips and ignore noise from a small set."""
import os, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT); sys.path.insert(0, os.path.join(ROOT, "scripts"))
import voice_regress as vr

ok = bad = 0
def chk(what, cond):
    global ok, bad
    if cond: ok += 1; print(f"  [PASS] {what}")
    else: bad += 1; print(f"  [FAIL] {what}")

def run(wers, t=0.5, device="cuda/float16", model="turbo"):
    rows = [{"clip": c, "wer": w, "cer": w / 2, "infer_s": t} for c, w in wers.items()]
    return vr.summarise(rows, {"model": model, "device": device})

names = [f"en0{i}" for i in range(1, 7)] + [f"ar0{i}" for i in range(1, 6)] + [f"mx0{i}" for i in range(1, 5)]
base = run({c: 0.2 for c in names})

same = vr.compare(base, run({c: 0.2 for c in names}))
chk("an identical run passes", not same["failures"] and not same["warnings"])

worse = vr.compare(base, run({c: 0.3 for c in names}))
chk("every clip 0.10 worse is a regression", len(worse["failures"]) == 1 and "worse" in worse["failures"][0])

one = {c: 0.2 for c in names}; one["en01"] = 1.0
single = vr.compare(base, run(one))
chk("one bad clip out of 15 is a warning, not a failure", not single["failures"] and single["warnings"])

better = vr.compare(base, run({c: 0.1 for c in names}))
chk("an improvement passes", not better["failures"])

slow = vr.compare(base, run({c: 0.2 for c in names}, t=0.8))
chk("a 60 % slower median fails", any("whisper time" in f for f in slow["failures"]))
tiny = vr.compare(base, run({c: 0.2 for c in names}, t=0.55))
chk("10 % slower is tolerated", not tiny["failures"])
other = vr.compare(base, run({c: 0.2 for c in names}, t=3.0, device="cpu/int8"))
chk("another device is not compared for speed", not other["failures"] and any("not compared" in n for n in other["notes"]))

lo, hi = vr.bootstrap_ci([0.1] * 10)
chk("the interval of identical differences is that value", abs(lo - 0.1) < 1e-9 and abs(hi - 0.1) < 1e-9)
none = vr.compare(base, run({"zz01": 0.1}))
chk("no clip in common fails loudly", none["failures"])
chk("clip kinds are named", vr.kind_of("ar03") == "arabic" and vr.kind_of("mx01") == "mixed" and vr.kind_of("long01") == "long" and vr.kind_of("noisy02") == "noisy")
print(f"{ok} passed, {bad} failed")
sys.exit(1 if bad else 0)
