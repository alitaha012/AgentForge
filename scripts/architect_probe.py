"""Time real architect turns: gathering vs designing, text vs voice style. No secrets printed."""
import os, sys, time, logging
sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, ".")
from dotenv import load_dotenv
load_dotenv(".env")
os.environ["AGENTFORGE_WARM_MODELS"] = "0"
from backend.features.interview import architect as A
from backend.container import ARCHITECT, RUNTIME

print("ask reasoning:", A.ASK_REASONING, "| design reasoning:", A.DESIGN_REASONING)
print("system prompt chars  gathering:", len(A.system_prompt(False)), " designing:", len(A.system_prompt(True)))

def run(label, hist, msg, **kw):
    t = time.time()
    try:
        text, spec, issues, h, prog = ARCHITECT.turn(hist, msg, "probe", **kw)
        print(f"{label}: {time.time()-t:.1f}s  reply {len(text)} chars  spec={'yes' if spec else 'no'}  filled={len((prog or {}).get('filled', {}))}")
        return h
    except Exception as e:
        print(f"{label}: FAILED after {time.time()-t:.1f}s: {str(e)[:200]}")
        return hist

full = ("I run a small bakery. Outcome: I know every Monday what sold best and what we wasted. "
        "Deliverable: a one page PDF report with a short plan for the week. "
        "Steps: read the sales spreadsheet, compute best sellers and waste, write the plan, make the PDF. "
        "Sources: the file sales.csv that I upload. Trigger: every Monday at 7 am. "
        "Limits: never email anyone and never change my files. Success: I can read it in two minutes.")
h = run("E. everything answered (gathering/ready turn)", [], full, voice=True)
h = run("F. 'yes, build it' (design turn, as the voice user would say)", h, "Yes, go ahead and build it.", voice=True)
h = None
if False: h = run("G. 'stop, stop' after the design", h, "Stop, stop, stop.", voice=True)
print("done")
