"""Load whisper and Piper in this process, run one clip and one sentence,
then write VRAM/RAM use to voice_budget.txt (next to the project).

Run by tools/measure_budget.bat; no arguments needed.
"""
from __future__ import annotations

import glob
import io
import os
import sys
import time
import traceback
from contextlib import redirect_stdout
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)
try:
    from dotenv import load_dotenv
    load_dotenv(ROOT / ".env")
except Exception:
    pass

out = io.StringIO()
def say(*a):
    print(*a)
    print(*a, file=out)

def snap(label: str) -> None:
    buf = io.StringIO()
    with redirect_stdout(buf):
        try:
            sys.argv = ["vram_budget.py"]
            import importlib.util
            spec = importlib.util.spec_from_file_location("vb", ROOT / "scripts" / "vram_budget.py")
            m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m); m.main()
        except Exception as e:
            print("snapshot failed:", e)
    say(f"\n--- {label} ---\n{buf.getvalue().strip()}")

try:
    snap("before loading anything")
    from backend.features.voice import service, tts
    t = time.time(); service.warm(); say(f"\nwhisper load: {time.time()-t:.1f}s, runtime {service.runtime()}")
    clips = sorted(glob.glob(str(ROOT / "tests" / "voice_clips" / "*.wav")))
    if clips:
        r = service.transcribe(clips[0])
        say(f"transcribed {Path(clips[0]).name}: {r.get('text','')!r} (whisper {r.get('infer_ms')} ms on {r.get('device')})")
    else:
        say("no .wav clips found in tests/voice_clips")
    snap("whisper loaded and used")
    if tts.available():
        for lang in ("en", "ar"):
            t = time.time(); tts.synthesize("This is a test sentence for memory." if lang == "en" else "هذه جملة اختبار", lang)
            say(f"piper {lang}: {time.time()-t:.1f}s")
    snap("whisper + piper")
    if os.environ.get("MEASURE_OLLAMA", "1") == "1":
        try:
            import json, urllib.request
            req = urllib.request.Request("http://127.0.0.1:11434/api/tags")
            tags = json.load(urllib.request.urlopen(req, timeout=3))
            names = [m["name"] for m in tags.get("models", [])]
            say(f"\nollama models installed: {names}")
            ps = json.load(urllib.request.urlopen("http://127.0.0.1:11434/api/ps", timeout=3))
            say("ollama loaded now: " + str([(m['name'], round(m.get('size_vram',0)/2**20), 'MiB vram', round(m.get('size',0)/2**20), 'MiB total') for m in ps.get('models', [])]))
        except Exception as e:
            say(f"\nollama not reachable: {e}")
except Exception:
    say("\nFAILED:\n" + traceback.format_exc())

(ROOT / "voice_budget.txt").write_text(out.getvalue(), encoding="utf-8")
say("\nwritten to voice_budget.txt")
