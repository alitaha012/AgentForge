"""Download the Smart Turn v3.2 end-of-turn model (8 MB) into models/smart-turn/.

    .venv\\Scripts\\python.exe scripts/fetch_turn_model.py
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from backend.features.voice.turn import FILE, URL  # noqa: E402
from fetch_model import fetch  # noqa: E402

dest = ROOT / "models" / "smart-turn" / FILE
dest.parent.mkdir(parents=True, exist_ok=True)
if dest.exists():
    print(f"already there: {dest}")
else:
    print(f"downloading {URL}")
    fetch(URL, dest)
    print(f"saved {dest} ({dest.stat().st_size / 1e6:.1f} MB)")
