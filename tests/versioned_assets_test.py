import os, re, sys
os.environ.setdefault("AGENTFORGE_DB", os.path.join(__import__("tempfile").gettempdir(), "versioned.db")); os.environ.setdefault("AGENTFORGE_WARM_MODELS", "0")
sys.path.insert(0, ".")
from fastapi.testclient import TestClient
from backend.app import app

ok = bad = 0
def chk(what, cond):
    global ok, bad
    if cond: ok += 1; print("  [PASS]", what)
    else: bad += 1; print("  [FAIL]", what)

c = TestClient(app)
r = c.get("/")
chk("the page is sent", r.status_code == 200)
chk("every script and style carries a version, so a changed file is never served from an old cache",
    not re.findall(r'(?:src|href)="/static/[^"?]+\.(?:js|css)"', r.text) and "?v=" in r.text)
chk("the page itself is revalidated each time", r.headers.get("cache-control") == "no-cache")
chk("the security policy is still sent", "Content-Security-Policy" in r.headers)
chk("a versioned address still serves the file", c.get(re.search(r'/static/js/features/camera\.js\?v=\d+', r.text).group(0)).status_code == 200)
print(ok, "passed", bad, "failed"); sys.exit(1 if bad else 0)
