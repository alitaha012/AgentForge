"""Many threads opening sessions at once must not hit 'cannot commit'."""
import os, sys, tempfile, threading
os.environ.setdefault("AGENTFORGE_DB", os.path.join(tempfile.gettempdir(), "db_threads.db"))
os.environ.setdefault("AGENTFORGE_WARM_MODELS", "0")
sys.path.insert(0, ".")
from backend.features.interview import repository

errors, ids = [], []
def work():
    for _ in range(60):
        try:
            sid = repository.create_session("u1")
            repository.set_messages(sid, [{"role": "user", "content": "x"}])
            ids.append(sid)
        except Exception as e:
            errors.append(repr(e))

ts = [threading.Thread(target=work) for _ in range(16)]
[t.start() for t in ts]; [t.join() for t in ts]
ok1 = not errors
ok2 = len(ids) == len(set(ids)) == 16 * 60
print(f"  [{'PASS' if ok1 else 'FAIL'}] no thread failed ({len(errors)} errors) {errors[:1]}")
print(f"  [{'PASS' if ok2 else 'FAIL'}] every session was stored ({len(ids)})")
print(f"{ok1 + ok2} passed, {2 - ok1 - ok2} failed")
sys.exit(0 if ok1 and ok2 else 1)
