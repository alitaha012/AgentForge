"""Time one architect-style model call, step by step. Prints no secrets."""
import os, sys, time, subprocess, json
sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, ".")
from dotenv import load_dotenv
load_dotenv(".env")
from backend.runtimes import hermes as H

keys = ["HERMES_PROVIDER","HERMES_MODEL","HERMES_INTERVIEW_MODEL","HERMES_INTERVIEW_PROVIDER",
        "HERMES_INTERVIEW_TOOLSETS","HERMES_INTERVIEW_LEAN","HERMES_PROFILE","HERMES_CLI_ARGS",
        "HERMES_CLI_TIMEOUT","AGENTFORGE_RETRIES","AGENTFORGE_FALLBACK_MODELS","AGENTFORGE_RETRY_BACKOFF"]
for k in keys:
    print(f"{k} = {os.getenv(k, '(unset)')}")

rt = H.HermesCliRuntime()
t = time.time(); p = subprocess.run([rt.bin, "--version"], capture_output=True, text=True, timeout=120)
print(f"\n1. hermes --version: {time.time()-t:.1f}s  {p.stdout.strip()[:60]}")

msgs = [{"role": "user", "content": "Reply with the single word: ok"}]
for label, kw in (("2. one-shot, interview role (as the chat does)", dict(role="interview")),
                  ("3. same again (warm)", dict(role="interview"))):
    t = time.time()
    try:
        out = rt.chat(msgs, **kw)
        print(f"{label}: {time.time()-t:.1f}s -> {out[:60]!r}")
    except Exception as e:
        print(f"{label}: FAILED after {time.time()-t:.1f}s: {str(e)[:300]}")

argv = rt._argv("x", role="interview")
print("\nargv shape:", [a if a != "x" else "<prompt>" for a in argv])
