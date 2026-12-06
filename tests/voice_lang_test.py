import os, sys
sys.path.insert(0, ".")
os.environ.setdefault("AGENTFORGE_WARM_MODELS", "0")
import numpy as np
from backend.features.voice import service as s

class M:
    def __init__(self, probs): self.p = probs
    def detect_language(self, a): return ("x", 0, self.p)

fails = 0
def chk(name, got, want):
    global fails
    ok = got == want
    fails += not ok
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}" + ("" if ok else f"  got {got!r} want {want!r}"))

a3 = np.zeros(16000 * 3, dtype=np.float32)
a1 = np.zeros(16000 // 2, dtype=np.float32)
chk("a weak Arabic guess does not flip an English session",
    s.pick_language(M([("ar", .6), ("en", .3)]), a3, "en")[0], "en")
chk("a sure Arabic clip does", s.pick_language(M([("ar", .95), ("en", .03)]), a3, "en")[0], "ar")
chk("a very short clip never flips the session",
    s.pick_language(M([("ar", .97), ("en", .01)]), a1, "en")[0], "en")
chk("languages outside the allowed set are ignored",
    s.pick_language(M([("es", .7), ("en", .2), ("ar", .1)]), a3, "")[0], "en")
q = np.full(100, 0.1, dtype=np.float32)
chk("a quiet clip is lifted to about 0.9", round(float(abs(s.level_up(q * 2, 0.2)).max()), 2), 0.9)
chk("lift is capped at 8x", round(float(abs(s.level_up(q * 0.1, 0.01)).max()), 2), 0.08)
chk("a normal clip is untouched", s.level_up(q * 6, 0.6)[0], np.float32(0.6))
chk("room noise is not amplified", round(float(abs(s.level_up(q * 0.05, 0.005)).max()), 4), 0.005)
print(f"{8 - fails} passed, {fails} failed")
sys.exit(1 if fails else 0)
