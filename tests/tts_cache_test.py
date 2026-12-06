"""Short spoken lines are made once; long ones are not kept."""
import os, sys, types
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from backend.features.voice import tts

ok = bad = 0
def chk(what, cond):
    global ok, bad
    if cond: ok += 1; print(f"  [PASS] {what}")
    else: bad += 1; print(f"  [FAIL] {what}")

calls = []
class FakeVoice:
    def synthesize_wav(self, text, wav, syn_config=None):
        calls.append(text)
        wav.setnchannels(1); wav.setsampwidth(2); wav.setframerate(22050)
        wav.writeframes(b"\0\0" * 10)
tts._load = lambda name: FakeVoice()
sys.modules.setdefault("piper", types.ModuleType("piper"))
cfg = types.ModuleType("piper.config")
cfg.SynthesisConfig = lambda length_scale=1.0: None
sys.modules["piper.config"] = cfg

a = tts.synthesize("Working on it.", "en")
b = tts.synthesize("Working on it.", "en")
chk("the same short line is synthesised once", calls == ["Working on it."] and a == b)
tts.synthesize("Working on it.", "en", rate=1.5)
chk("another speed is a different clip", len(calls) == 2)
tts.synthesize("جاري العمل", "ar")
chk("another language is a different clip", len(calls) == 3)
long = "word " * 40
tts.synthesize(long, "en"); tts.synthesize(long, "en")
chk("long text is not cached", calls.count(long.strip()) == 2)
for i in range(80):
    tts.synthesize(f"line {i}", "en")
chk("the cache stays bounded", len(tts._CACHE) <= tts._CACHE_MAX)
print(f"{ok} passed, {bad} failed")
sys.exit(1 if bad else 0)
