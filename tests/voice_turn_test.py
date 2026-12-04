"""End-of-turn model wrapper: window, padding, thresholds, graceful absence."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import numpy as np
from backend.features.voice import turn

ok = bad = 0
def chk(what, cond):
    global ok, bad
    if cond: ok += 1; print(f"  [PASS] {what}")
    else: bad += 1; print(f"  [FAIL] {what}")

class FE:
    def __call__(self, a, padding=0, chunk_length=None):
        self.n = len(a)
        return np.zeros((80, 800), dtype=np.float32)
fe = FE()
f = turn.features(np.zeros(16000, dtype=np.float32), fe)
chk("short audio is padded to 8 s at the front", fe.n == 128000 and f.shape == (1, 80, 800))
turn.features(np.ones(16000 * 20, dtype=np.float32), fe)
chk("long audio keeps only the last 8 s", fe.n == 128000)

for k in ("AGENTFORGE_SMART_TURN_DONE", "AGENTFORGE_SMART_TURN_UNSURE"): os.environ.pop(k, None)
chk("0.95 is done", turn.verdict(0.95)["state"] == "done")
chk("0.5 is maybe", turn.verdict(0.5)["state"] == "maybe")
chk("0.1 is unsure", turn.verdict(0.1)["state"] == "unsure")
chk("no probability, no verdict", turn.verdict(None) == {})
os.environ["AGENTFORGE_SMART_TURN_DONE"] = "0.6"
chk("thresholds can be changed", turn.verdict(0.65)["state"] == "done")
os.environ.pop("AGENTFORGE_SMART_TURN_DONE")

os.environ["AGENTFORGE_SMART_TURN_MODEL"] = "/no/such/model.onnx"
chk("a missing model means unavailable and no answer", turn.available() is False and turn.probability(np.zeros(16000)) is None)
os.environ["AGENTFORGE_SMART_TURN"] = "0"
chk("it can be switched off", turn.enabled() is False)
print(f"{ok} passed, {bad} failed")
sys.exit(1 if bad else 0)
