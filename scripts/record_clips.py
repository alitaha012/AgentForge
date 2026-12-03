"""Record the voice test clips one by one: it shows each sentence, you read it.

    .venv\\Scripts\\python.exe -m pip install sounddevice      (once; only this tool needs it)
    .venv\\Scripts\\python.exe scripts/record_clips.py
    .venv\\Scripts\\python.exe scripts/record_clips.py --only en,ar   # just those prefixes
    .venv\\Scripts\\python.exe scripts/record_clips.py --redo          # record again over old ones

For each sentence in tests/voice_clips/*.txt:
  Enter  = start recording      s = skip      q = quit
  Enter  = stop recording
  Enter  = keep it              r = record it again
Saves NAME.wav (16 kHz, mono) next to NAME.txt. Clips that already exist are skipped.
"""
from __future__ import annotations

import argparse
import sys
import wave
from pathlib import Path

RATE = 16000
FOLDER = Path(__file__).resolve().parent.parent / "tests" / "voice_clips"


def record(sd, np):
    frames = []

    def grab(indata, count, when, status):
        frames.append(indata.copy())

    with sd.InputStream(samplerate=RATE, channels=1, dtype="int16", callback=grab):
        input("   ● recording… press Enter to stop ")
    return np.concatenate(frames).reshape(-1) if frames else np.zeros(0, "int16")


def save(path: Path, pcm) -> None:
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(pcm.tobytes())


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--only", default="", help="comma list of name prefixes, e.g. en,ar")
    ap.add_argument("--redo", action="store_true")
    ap.add_argument("--folder", default=str(FOLDER))
    a = ap.parse_args()
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    try:
        import numpy as np
        import sounddevice as sd
    except ImportError:
        print("Install the recorder once with:\n  "
              f'"{sys.executable}" -m pip install sounddevice')
        return 2

    folder = Path(a.folder)
    prefixes = tuple(p.strip() for p in a.only.split(",") if p.strip())
    todo = [t for t in sorted(folder.glob("*.txt"))
            if (not prefixes or t.stem.startswith(prefixes))
            and (a.redo or not t.with_suffix(".wav").exists())]
    print(f"{len(todo)} sentences to record. Mic: {sd.query_devices(kind='input')['name']}\n")
    for i, txt in enumerate(todo, 1):
        text = txt.read_text("utf-8").strip()
        while True:
            print(f"[{i}/{len(todo)}] {txt.stem}\n   {text}")
            if txt.stem.startswith("pause"):
                print("   (say the first part, stay silent ~2 seconds, then the rest)")
            if txt.stem.startswith("noisy"):
                print("   (do this one with a fan, TV or street noise behind you)")
            cmd = input("   Enter = start, s = skip, q = quit: ").strip().lower()
            if cmd == "q":
                return 0
            if cmd == "s":
                break
            pcm = record(sd, np)
            secs = len(pcm) / RATE
            peak = float(abs(pcm).max()) / 32768 if len(pcm) else 0.0
            note = ("  TOO QUIET: move closer or raise the mic level" if peak < 0.03
                    else "  too loud, it may be clipping" if peak > 0.98 else "")
            print(f"   {secs:.1f} s, level {peak:.2f}{note}")
            if input("   Enter = keep, r = again: ").strip().lower() == "r":
                continue
            save(txt.with_suffix(".wav"), pcm)
            print("   saved\n")
            break
    print("Done. Now run the benchmark (see tests/voice_clips/README.md).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
