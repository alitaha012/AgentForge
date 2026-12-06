"""Profiles are created once, in the background, even when asked many times at once."""
import os, sys, threading, time, types
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["HERMES_PROFILE_MODE"] = "per_user"
from backend.runtimes import profiles

ok = bad = 0
def chk(what, cond):
    global ok, bad
    if cond: ok += 1; print(f"  [PASS] {what}")
    else: bad += 1; print(f"  [FAIL] {what}")

creates = []
def fake_run(args, timeout=180):
    if args[:2] == ["profile", "create"]:
        time.sleep(0.2)
        creates.append(args[2])
    return types.SimpleNamespace(returncode=0, stdout="", stderr="")
profiles._run = fake_run
profiles.list_profiles = lambda refresh=False: set()
profiles.SUPERVISOR_PROVIDER = ""

t0 = time.time()
started = profiles.warm("alice")
chk("warm returns at once", time.time() - t0 < 0.1 and started is True)
chk("a second call while warming does nothing", profiles.warm("alice") is False)
for _ in range(50):
    if profiles.is_warm("alice") and "alice" not in profiles._warming: break
    time.sleep(0.05)
chk("the main profile exists after warming", profiles.is_warm("alice"))
chk("each profile was created exactly once", len(creates) == len(set(creates)) and len(creates) >= 1)

creates.clear()
res = []
ts = [threading.Thread(target=lambda: res.append(profiles.ensure("bob"))) for _ in range(5)]
[t.start() for t in ts]; [t.join() for t in ts]
chk("five simultaneous first messages create the profile once", creates.count(profiles.profile_id("bob")) == 1)
chk("all five get the same profile", len(set(res)) == 1 and res[0] == profiles.profile_id("bob"))
chk("no username, no work", profiles.warm("") is False)
print(f"{ok} passed, {bad} failed")
sys.exit(1 if bad else 0)
