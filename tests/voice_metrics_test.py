import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from backend.features.voice import metrics

ok = bad = 0
def chk(what, cond):
    global ok, bad
    if cond: ok += 1; print(f"  [PASS] {what}")
    else: bad += 1; print(f"  [FAIL] {what}")

chk("empty summary has zeros", metrics.summary()["turns"] == 0 and metrics.summary()["words_ms"]["p95"] == 0)
for ms in (100, 200, 300, 400, 1000):
    metrics.record(words_ms=ms, device="cuda/float16", model="turbo", heard=ms != 400)
s = metrics.summary()
chk("turns are counted", s["turns"] == 5 and s["heard"] == 4 and s["nothing_heard"] == 1)
chk("median and slowest are right", s["words_ms"]["p50"] == 300 and s["words_ms"]["max"] == 1000)
chk("device and model are reported", s["device"] == "cuda/float16" and s["model"] == "turbo")
metrics.record_error("boom")
s = metrics.summary()
chk("errors are counted and shown", s["errors"] == 1 and s["recent_errors"] == ["boom"] and s["turns"] == 5)
for _ in range(300): metrics.record(words_ms=1)
chk("only the last 200 turns are kept", metrics.summary()["turns"] <= 200)
print(f"{ok} passed, {bad} failed")
sys.exit(1 if bad else 0)
