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

# silence hallucinations: filler phrases and segments whisper marks as silent
chk("English filler is recognised", service.is_filler("Thank you."))
chk("an Arabic subtitle credit is recognised", service.is_filler("ترجمة نانسي قنقر"))
chk("real speech is not filler", not service.is_filler("Start the research agent"))
class Seg:
    def __init__(self, text, ns, lp): self.text, self.no_speech_prob, self.avg_logprob = text, ns, lp
segs = [Seg("hello there", 0.05, -0.2), Seg("made up", 0.9, -1.8), Seg("quiet but sure", 0.9, -0.3)]
chk("only segments that are both silent and unsure are dropped",
    service._join(segs) == "hello there quiet but sure")
chk("a plain model name is passed through", service.model_source("small") == "small")
import tempfile, pathlib
from backend import config as _cfg
d = pathlib.Path(tempfile.mkdtemp()); (d / "models").mkdir()
old_root = _cfg.PROJECT_ROOT; _cfg.PROJECT_ROOT = d
chk("a downloaded model folder resolves inside the project", service.model_source("models") == str(d / "models"))
_cfg.PROJECT_ROOT = old_root
os.environ["AGENTFORGE_WHISPER_HOTWORDS"] = "Dify, MCP"
chk("the hint is used for auto-detect and English", service.hotwords_for("") == "Dify, MCP" and service.hotwords_for("en") == "Dify, MCP")
chk("the hint is left out for Arabic", service.hotwords_for("ar") is None and service.hotwords_for("ar-LB") is None)
os.environ.pop("AGENTFORGE_WHISPER_HOTWORDS")
chk("no setting, no hint", service.hotwords_for("en") is None)
service._MODEL, service._DEVICE, service._LAST_USED = object(), "cuda/float16", 1000.0
os.environ["AGENTFORGE_WHISPER_IDLE_MIN"] = "0"
chk("idle unload is off by default", service.unload_if_idle(now=10**9) is False and service._MODEL is not None)
os.environ["AGENTFORGE_WHISPER_IDLE_MIN"] = "5"
chk("a recently used model stays loaded", service.unload_if_idle(now=1000.0 + 299) is False)
chk("an idle model is dropped", service.unload_if_idle(now=1000.0 + 301) is True and service._MODEL is None)
chk("dropping twice is harmless", service.unload_if_idle(now=10**9) is False)
os.environ.pop("AGENTFORGE_WHISPER_IDLE_MIN")
print(f"{ok} passed, {bad} failed")
sys.exit(1 if bad else 0)
