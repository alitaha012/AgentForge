"""Download a whisper model from HuggingFace with visible speed and resume.

    .venv\\Scripts\\python.exe scripts/fetch_model.py
    .venv\\Scripts\\python.exe scripts/fetch_model.py --repo Systran/faster-whisper-large-v3 --name large-v3

Saves into models/whisper/<name>/ . If the connection drops or stalls it waits and
continues from where it stopped, so you can also Ctrl+C and run it again.
Use the folder as the model name afterwards:
    set AGENTFORGE_WHISPER_MODEL=models/whisper/large-v3-turbo
    voice_bench.py stt --models models/whisper/large-v3-turbo ...
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NEEDED = ("config.json", "model.bin", "tokenizer.json", "vocabulary.json",
          "vocabulary.txt", "preprocessor_config.json")


def fetch(url: str, dest: Path, timeout: int = 30) -> None:
    part = dest.with_suffix(dest.suffix + ".part")
    while True:
        have = part.stat().st_size if part.exists() else 0
        req = urllib.request.Request(url, headers={"User-Agent": "agentforge-fetch"})
        if have:
            req.add_header("Range", f"bytes={have}-")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                if have and r.status != 206:      # server ignored Range: start over
                    have = 0
                    part.unlink(missing_ok=True)
                total = have + int(r.headers.get("Content-Length") or 0)
                started, shown, got = time.time(), 0.0, have
                with open(part, "ab" if have else "wb") as f:
                    while True:
                        chunk = r.read(1 << 20)
                        if not chunk:
                            break
                        f.write(chunk)
                        got += len(chunk)
                        now = time.time()
                        if now - shown >= 3:
                            shown = now
                            rate = (got - have) / max(now - started, 1e-6) / 1e6
                            pct = f"{100 * got / total:5.1f}%" if total else ""
                            print(f"  {dest.name}: {got / 1e6:8.1f} / {total / 1e6:.1f} MB "
                                  f"{pct}  {rate:.2f} MB/s", flush=True)
            if total and got < total:
                raise ConnectionError(f"connection closed at {got / 1e6:.1f} of "
                                      f"{total / 1e6:.1f} MB")
            part.replace(dest)
            return
        except Exception as e:
            print(f"  {dest.name}: {e.__class__.__name__}: {str(e)[:80]}; "
                  f"retrying in 5 s (it resumes)", flush=True)
            time.sleep(5)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--repo", default="mobiuslabsgmbh/faster-whisper-large-v3-turbo")
    ap.add_argument("--name", default="large-v3-turbo")
    ap.add_argument("--base", default="https://huggingface.co")
    a = ap.parse_args()
    out = ROOT / "models" / "whisper" / a.name
    out.mkdir(parents=True, exist_ok=True)
    with urllib.request.urlopen(f"{a.base}/api/models/{a.repo}", timeout=30) as r:
        files = [s["rfilename"] for s in json.load(r)["siblings"]]
    todo = [f for f in files if f in NEEDED]
    print(f"{a.repo}: downloading {', '.join(todo)} into {out}")
    for name in todo:
        dest = out / name
        if dest.exists():
            print(f"  {name}: already there")
            continue
        fetch(f"{a.base}/{a.repo}/resolve/main/{name}", dest)
    print(f"\nDone. Model folder: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
