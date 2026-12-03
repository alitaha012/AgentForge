"""Measure the voice pipeline on this machine: Piper speed and whisper speed/accuracy.

    python scripts/voice_bench.py tts
    python scripts/voice_bench.py stt --models base,small --device auto
    python scripts/voice_bench.py stt --clips my_clips/   # NAME.wav + NAME.txt

The stt test speaks its own test sentences with Piper (English and Arabic),
so it needs no recordings, but synthetic speech is clean: use --clips with
your own recordings for numbers that reflect your microphone and room.
Results print as a table and are saved to --out (JSON) so a run before and
after a change can be compared.
"""
from __future__ import annotations

import argparse
import io
import json
import os
import re
import sys
import time
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

SENTENCES = {
    "en": ["Hello, can you hear me.",
           "Start the research agent and send me the summary when it is done.",
           "The build finished and three files are ready for you to review."],
    "ar": ["مرحبا كيف حالك اليوم.",
           "انتهى البناء وثلاثة ملفات جاهزة للمراجعة."],
}


def rss_mb() -> float:
    try:
        import psutil
        return psutil.Process().memory_info().rss / 1e6
    except Exception:
        try:
            import resource
            return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024
        except Exception:
            return 0.0


def vram_mb() -> int:
    """GPU memory in use right now, from nvidia-smi (0 when there is none)."""
    import shutil
    import subprocess
    smi = shutil.which("nvidia-smi")
    if not smi:
        return 0
    try:
        out = subprocess.run([smi, "--query-gpu=memory.used",
                              "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, timeout=10).stdout
        return int(out.strip().splitlines()[0])
    except Exception:
        return 0


def edit_distance(a, b) -> int:
    prev = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        cur = [i]
        for j, y in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[-1] + 1, prev[j - 1] + (x != y)))
        prev = cur
    return prev[-1]


_ARABIC_FOLD = {
    ord("أ"): "ا", ord("إ"): "ا", ord("آ"): "ا", ord("ٱ"): "ا",
    ord("ى"): "ي", ord("ـ"): None}


def norm(text: str) -> str:
    text = text.translate(_ARABIC_FOLD)
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", text.lower())).strip()


def wer(ref: str, hyp: str) -> float:
    r, h = norm(ref).split(), norm(hyp).split()
    return edit_distance(r, h) / max(1, len(r))


def cer(ref: str, hyp: str) -> float:
    r, h = norm(ref), norm(hyp)
    return edit_distance(r, h) / max(1, len(r))


def wav_seconds(data: bytes) -> float:
    with wave.open(io.BytesIO(data)) as w:
        return w.getnframes() / w.getframerate()


def to_16k(data: bytes) -> bytes:
    import numpy as np
    with wave.open(io.BytesIO(data)) as w:
        rate = w.getframerate()
        pcm = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16)
    if rate != 16000:
        n = int(len(pcm) * 16000 / rate)
        pcm = np.interp(np.linspace(0, len(pcm) - 1, n),
                        np.arange(len(pcm)), pcm).astype(np.int16)
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000)
        w.writeframes(pcm.tobytes())
    return out.getvalue()


def need(module: str, why: str) -> None:
    import importlib.util
    if importlib.util.find_spec(module) is None:
        print(f"\n{module} is not installed in this Python ({sys.executable}), "
              f"and {why}.\nInstall the voice packages with:\n  "
              f'"{sys.executable}" -m pip install --default-timeout=120 '
              f"--retries 10 -r requirements/voice.txt")
        sys.exit(2)


def bench_tts() -> list:
    need("piper", "the TTS benchmark needs it")
    from backend.features.voice import tts
    rows = []
    for lang, lines in SENTENCES.items():
        t = time.perf_counter(); tts._load(tts.voice_name(lang))
        load = time.perf_counter() - t
        tts.synthesize(lines[0], lang)
        for line in lines:
            t = time.perf_counter(); data = tts.synthesize(line, lang)
            took = time.perf_counter() - t
            audio = wav_seconds(data)
            rows.append({"kind": "tts", "lang": lang, "chars": len(line),
                         "load_s": round(load, 2), "synth_s": round(took, 3),
                         "audio_s": round(audio, 2), "rtf": round(took / audio, 3)})
            print(rows[-1])
    return rows


def collect_clips(folder: str | None) -> list:
    if folder:
        out = []
        exts = {".wav", ".m4a", ".mp3", ".webm", ".ogg", ".flac", ".mp4"}
        for audio in sorted(p for p in Path(folder).iterdir()
                            if p.suffix.lower() in exts):
            ref = audio.with_suffix(".txt")
            if not ref.is_file():
                continue
            text = ref.read_text("utf8").strip()
            arabic = len(re.findall("[\u0600-\u06ff]", text))
            latin = len(re.findall("[A-Za-z]", text))
            # one language per clip; mixed clips go in as auto-detect ("")
            # so code-switching is what is being tested
            lang = "" if arabic and latin else ("ar" if arabic else "en")
            out.append((audio.name, lang, text, audio.read_bytes(), audio.suffix))
        return out
    from backend.features.voice import tts
    out = []
    for lang, lines in SENTENCES.items():
        for i, line in enumerate(lines):
            out.append((f"{lang}{i}", lang, line, to_16k(tts.synthesize(line, lang)), ".wav"))
    return out


def bench_stt(models: list, device: str, beam: int, folder: str | None,
              hotwords: str = "") -> list:
    import tempfile
    os.environ["AGENTFORGE_WHISPER_DEVICE"] = device
    os.environ["AGENTFORGE_WHISPER_BEAM"] = str(beam)
    os.environ["AGENTFORGE_WHISPER_HOTWORDS"] = hotwords
    from backend.features.voice import service
    need("faster_whisper", "the STT benchmark needs it")
    if not folder:
        need("piper", "the test sentences are spoken with it (or pass --clips "
                      "with your own NAME.wav + NAME.txt files)")
    clips = collect_clips(folder)
    rows = []
    for name in models:
        os.environ["AGENTFORGE_WHISPER_MODEL"] = name
        service._MODEL = None
        print(f"loading {name} (a first run downloads it: base 140 MB, small "
              f"480 MB, large-v3-turbo 1.6 GB, large-v3 3 GB)...", flush=True)
        before, vram_before = rss_mb(), vram_mb()
        t = time.perf_counter(); service._load()
        load = time.perf_counter() - t
        vram = vram_mb() - vram_before
        print(f"{name}: loaded in {load:.1f}s on {service.runtime()['device']}, "
              f"+{rss_mb() - before:.0f} MB RAM, +{vram} MB VRAM")
        for cid, lang, ref, data, ext in clips:
            with tempfile.NamedTemporaryFile(suffix=ext, delete=False) as f:
                f.write(data)
            try:
                service.transcribe(f.name, lang)  # warm
                t = time.perf_counter(); out = service.transcribe(f.name, lang)
                took = time.perf_counter() - t
            finally:
                os.unlink(f.name)
            row = {"kind": "stt", "model": name, "clip": cid, "lang": lang,
                   "device": service.runtime()["device"], "load_s": round(load, 2),
                   "vram_mb": vram,
                   "audio_s": out["seconds"], "infer_s": round(took, 3),
                   "rtf": round(took / max(0.1, out["seconds"]), 3),
                   "wer": round(wer(ref, out["text"]), 3),
                   "cer": round(cer(ref, out["text"]), 3), "heard": out["text"]}
            rows.append(row)
            print(row)
    return rows


def summarise(rows: list) -> None:
    """Average WER/CER and time per model and kind of clip."""
    groups: dict = {}
    for r in rows:
        kind = {"ar": "arabic", "mx": "mixed", "en": "english"}.get(r["clip"][:2], "other")
        if r["clip"].startswith(("noisy", "pause", "long")):
            kind = r["clip"].rstrip("0123456789.wavm4pfl")[:5] or kind
        groups.setdefault((r["model"], kind), []).append(r)
    print("\nmodel            clips   WER    CER   s/clip")
    for (model, kind), rs in sorted(groups.items()):
        n = len(rs)
        print(f"{model:<12} {kind:<8} {n:>2}  {sum(x['wer'] for x in rs)/n:5.2f}  "
              f"{sum(x['cer'] for x in rs)/n:5.2f}  {sum(x['infer_s'] for x in rs)/n:5.2f}")


def main() -> int:
    import faulthandler
    faulthandler.enable()            # a native crash prints where it happened
    try:
        sys.stdout.reconfigure(line_buffering=True)
    except Exception:
        pass
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("what", choices=["tts", "stt"])
    ap.add_argument("--models", default="base")
    ap.add_argument("--device", default="auto", help="auto, cpu or cuda")
    ap.add_argument("--beam", type=int, default=5)
    ap.add_argument("--hotwords", default="",
                    help='names to lean towards, e.g. "Dify, AgentForge, MCP"')
    ap.add_argument("--clips", help="folder of NAME.wav + NAME.txt pairs")
    ap.add_argument("--out", default="voice_bench.json")
    a = ap.parse_args()
    rows = bench_tts() if a.what == "tts" else bench_stt(
        a.models.split(","), a.device, a.beam, a.clips, a.hotwords)
    Path(a.out).write_text(json.dumps(rows, ensure_ascii=False, indent=1), "utf8")
    if a.what == "stt" and rows:
        summarise(rows)
    print("saved", a.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
