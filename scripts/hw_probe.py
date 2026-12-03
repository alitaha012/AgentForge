"""Print what this laptop can give the voice stack: GPU, VRAM, RAM, CPU, runtimes.

    .venv\\Scripts\\python.exe scripts/hw_probe.py

Paste the output when choosing models: the VRAM line decides which whisper
size and which TTS engine fit next to each other.
"""
from __future__ import annotations

import os
import platform
import shutil
import subprocess
import sys


def run(cmd: list) -> str:
    try:
        return subprocess.run(cmd, capture_output=True, text=True,
                              timeout=20).stdout.strip()
    except Exception as e:
        return f"({e.__class__.__name__})"


def ram_gb() -> str:
    try:
        import psutil
        return f"{psutil.virtual_memory().total / 2**30:.1f} GB"
    except Exception:
        pass
    if sys.platform == "win32":
        import ctypes

        class MS(ctypes.Structure):
            _fields_ = [("l", ctypes.c_ulong), ("m", ctypes.c_ulong),
                        ("total", ctypes.c_ulonglong), ("a", ctypes.c_ulonglong),
                        ("b", ctypes.c_ulonglong), ("c", ctypes.c_ulonglong),
                        ("d", ctypes.c_ulonglong), ("e", ctypes.c_ulonglong),
                        ("f", ctypes.c_ulonglong)]
        m = MS(); m.l = ctypes.sizeof(MS)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
        return f"{m.total / 2**30:.1f} GB"
    return "unknown"


def main() -> None:
    print("os:", platform.platform())
    print("python:", sys.version.split()[0], sys.executable)
    print("cpu:", platform.processor() or "?", "| logical cores:", os.cpu_count())
    print("ram:", ram_gb())
    smi = shutil.which("nvidia-smi")
    if smi:
        print("gpu:", run([smi, "--query-gpu=name,memory.total,memory.used,"
                           "driver_version", "--format=csv,noheader"]))
    else:
        print("gpu: nvidia-smi not found (no NVIDIA driver on PATH)")
    for mod in ("ctranslate2", "onnxruntime", "faster_whisper", "piper",
                "sherpa_onnx", "torch"):
        try:
            m = __import__(mod)
            print(f"{mod}:", getattr(m, "__version__", "installed"))
        except Exception:
            print(f"{mod}: not installed")
    try:
        import ctranslate2
        print("ctranslate2 cuda devices:", ctranslate2.get_cuda_device_count(),
              "| compute types:", sorted(ctranslate2.get_supported_compute_types("cuda"))
              if ctranslate2.get_cuda_device_count() else "n/a")
    except Exception as e:
        print("ctranslate2 cuda check failed:", str(e)[:120])
    try:
        import onnxruntime
        print("onnxruntime providers:", onnxruntime.get_available_providers())
    except Exception:
        pass


if __name__ == "__main__":
    main()
