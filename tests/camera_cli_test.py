import json, os, sys, tempfile, threading
from http.server import BaseHTTPRequestHandler, HTTPServer
sys.path.insert(0, ".")
os.environ.setdefault("AGENTFORGE_WARM_MODELS", "0")
from click.testing import CliRunner
from backend.cli import cli

ok = bad = 0
def chk(what, cond):
    global ok, bad
    if cond: ok += 1; print("  [PASS]", what)
    else: bad += 1; print("  [FAIL]", what)

state = {"ready": False, "polls": 0, "prepared": 0, "err": ""}
def models():
    done = state["ready"]
    m = {n: {"ready": done, "busy": not done and not state["err"], "error": state["err"]}
         for n in ("face_landmarker.task", "pose_landmarker_lite.task")}
    return {"ready": done, "models": m}

class H(BaseHTTPRequestHandler):
    def _send(self, obj, code=200):
        raw = json.dumps(obj).encode()
        self.send_response(code); self.send_header("Content-Length", str(len(raw))); self.end_headers()
        self.wfile.write(raw)
    def do_GET(self):
        if self.path == "/api/vision/models":
            state["polls"] += 1
            if state["polls"] >= 3 and not state["err"]: state["ready"] = True
            return self._send(models())
        self._send({}, 404)
    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0)); self.rfile.read(n)
        if self.path == "/api/vision/models/prepare":
            state["prepared"] += 1
            return self._send(models())
        self._send({}, 404)
    def log_message(self, *a): pass

srv = HTTPServer(("127.0.0.1", 0), H)
threading.Thread(target=srv.serve_forever, daemon=True).start()
home = tempfile.mkdtemp()
env = {"AGENTFORGE_HOME": home, "AGENTFORGE_URL": f"http://127.0.0.1:{srv.server_address[1]}"}
os.makedirs(home, exist_ok=True)
open(os.path.join(home, "session.json"), "w").write(json.dumps({"server": env["AGENTFORGE_URL"], "token": "t"}))
r = CliRunner()

res = r.invoke(cli, ["camera", "status"], env=env)
chk("status says the models are not ready and what to run", "not ready" in res.output and "camera prepare" in res.output)
chk("status lists both model files", "face_landmarker.task" in res.output and "pose_landmarker_lite.task" in res.output)

res = r.invoke(cli, ["camera", "prepare", "--timeout", "30"], env=env)
chk("prepare starts the download once", state["prepared"] == 1)
chk("prepare waits and reports ready", "models are ready" in res.output and res.exit_code == 0)
chk("ready output says only text hints leave the machine", "short text hints" in res.output)

res = r.invoke(cli, ["--json", "camera", "status"], env=env)
chk("json output is the raw status", json.loads(res.output).get("ready") is True)

state.update(ready=False, polls=0, err="The camera model could not be downloaded.")
res = r.invoke(cli, ["camera", "prepare", "--timeout", "10"], env=env)
chk("a failed download is reported, not hidden", "could not be downloaded" in res.output and "not ready" in res.output)

res = r.invoke(cli, ["camera", "prepare", "--no-wait"], env=env)
chk("no-wait returns at once", res.exit_code == 0)
print(f"\n{ok} passed, {bad} failed")
sys.exit(1 if bad else 0)
