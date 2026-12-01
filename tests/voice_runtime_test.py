"""Whisper device choice and the GPU-to-CPU fallback, with no model download."""
import os, sys, types
sys.path.insert(0, ".")
os.environ.setdefault("AGENTFORGE_WARM_MODELS", "0")
from backend.features.voice import service

ok = bad = 0
def chk(what, cond):
    global ok, bad
    if cond: ok += 1; print("  [PASS]", what)
    else: bad += 1; print("  [FAIL]", what)

def fake_ct2(n):
    m = types.ModuleType("ctranslate2"); m.get_cuda_device_count = lambda: n
    sys.modules["ctranslate2"] = m

for k in ("AGENTFORGE_WHISPER_DEVICE", "AGENTFORGE_WHISPER_COMPUTE"):
    os.environ.pop(k, None)

fake_ct2(1)
chk("auto picks the GPU when one is visible", service.pick_runtime() == ("cuda", "float16"))
fake_ct2(0)
chk("auto picks the CPU when none is", service.pick_runtime() == ("cpu", "int8"))
os.environ["AGENTFORGE_WHISPER_DEVICE"] = "cpu"; fake_ct2(1)
chk("cpu can be forced", service.pick_runtime() == ("cpu", "int8"))
os.environ["AGENTFORGE_WHISPER_DEVICE"] = "auto"
os.environ["AGENTFORGE_WHISPER_COMPUTE"] = "int8_float16"
chk("compute type can be named", service.pick_runtime() == ("cuda", "int8_float16"))
del os.environ["AGENTFORGE_WHISPER_COMPUTE"]

service._fall_back_to_cpu(RuntimeError("CUDA out of memory"))
chk("after a GPU failure auto stays on the CPU", service.pick_runtime() == ("cpu", "int8"))
service._FORCE_CPU = False

# a failing GPU load falls back to the CPU instead of raising
calls = []
fw = types.ModuleType("faster_whisper")
class WM:
    def __init__(self, name, device, compute_type):
        calls.append(device)
        self.device = device
    def transcribe(self, audio, **kw):
        if self.device == "cuda": raise RuntimeError("cublas64_12.dll not found")
        return iter([]), None
fw.WhisperModel = WM
sys.modules["faster_whisper"] = fw
service._MODEL = None
os.environ["AGENTFORGE_WHISPER_DEVICE"] = "cuda"
service._load()
chk("a GPU that fails its self-test at load falls back to the CPU", calls == ["cuda", "cpu"] and service.runtime()["device"] == "cpu/int8")
print(f"{ok} passed, {bad} failed")
sys.exit(1 if bad else 0)
