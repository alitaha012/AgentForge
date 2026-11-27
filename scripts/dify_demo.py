"""Check AgentForge and Dify working together, and write the results down.

It runs the steps of the Dify demonstration against live servers and prints a
Markdown report (also saved with --report) that can go straight into the
test report. Steps whose inputs you did not give are marked SKIPPED.

  python scripts/dify_demo.py --agentforge http://localhost:8000 \
      --user ali --password '...' --team "My team" \
      --dify-url http://localhost/v1 --app-key app-xxxx \
      --kb-key dataset-xxxx --kb-id <uuid> --front-key app-yyyy \
      --ask "Summarise last month" --report dify-report.md

  --front-key is the key of a Dify chatflow that calls the team (see
  docs/DIFY-DEMO.md): the same question is timed standalone and through Dify.
Nothing here deletes anything; connectors it creates are named demo_*.
"""
from __future__ import annotations

import argparse
import http.cookiejar
import json
import sys
import time
import urllib.error
import urllib.request

OK, FAIL, SKIP = "PASS", "FAIL", "SKIPPED"


class Api:
    def __init__(self, base: str) -> None:
        self.base = base.rstrip("/")
        self.jar = http.cookiejar.CookieJar()
        self.op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))

    def call(self, method, path, body=None, headers=None, timeout=60, base=None):
        data = None if body is None else json.dumps(body).encode()
        h = {"Content-Type": "application/json", **(headers or {})}
        req = urllib.request.Request((base or self.base) + path, data=data, method=method, headers=h)
        try:
            with self.op.open(req, timeout=timeout) as r:
                raw = r.read().decode("utf-8", "replace")
                return r.status, (json.loads(raw) if raw.strip() else {})
        except urllib.error.HTTPError as e:
            raw = e.read().decode("utf-8", "replace")
            try:
                return e.code, json.loads(raw)
            except ValueError:
                return e.code, {"detail": raw[:200]}


def dify_stream(url: str, key: str, query: str, timeout: int = 300):
    """Ask a Dify chat app (streaming) and return (answer, seconds)."""
    body = json.dumps({"inputs": {}, "query": query, "response_mode": "streaming",
                       "user": "agentforge-demo"}).encode()
    req = urllib.request.Request(url.rstrip("/") + "/chat-messages", data=body, method="POST",
                                 headers={"Authorization": "Bearer " + key,
                                          "Content-Type": "application/json"})
    t0 = time.time()
    parts = []
    with urllib.request.urlopen(req, timeout=timeout) as r:
        for raw in r:
            line = raw.decode("utf-8", "replace").strip()
            if not line.startswith("data:"):
                continue
            try:
                ev = json.loads(line[5:])
            except ValueError:
                continue
            if ev.get("event") in ("message", "agent_message"):
                parts.append(ev.get("answer") or "")
            elif ev.get("event") == "error":
                raise RuntimeError(ev.get("message") or "Dify reported an error")
    return "".join(parts).strip(), time.time() - t0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--agentforge", default="http://localhost:8000")
    ap.add_argument("--user", required=True)
    ap.add_argument("--password", required=True)
    ap.add_argument("--team", required=True, help="name of an existing team")
    ap.add_argument("--ask", default="In two sentences, what can you do for me?")
    ap.add_argument("--wait", type=int, default=100, help="seconds to wait for the team")
    ap.add_argument("--dify-url", default="", help="Dify API address, ending in /v1")
    ap.add_argument("--app-key", default="")
    ap.add_argument("--kb-key", default="")
    ap.add_argument("--kb-id", default="")
    ap.add_argument("--front-key", default="", help="key of a Dify chatflow that calls the team")
    ap.add_argument("--report", default="")
    a = ap.parse_args()

    rows = []

    def step(name, status, secs, detail):
        rows.append((name, status, secs, detail))
        print(f"[{status}] {name} ({secs:.1f}s) {detail}")

    api = Api(a.agentforge)
    t = time.time()
    code, out = api.call("POST", "/api/auth/login", {"username": a.user, "password": a.password})
    step("Sign in to AgentForge", OK if code == 200 else FAIL, time.time() - t,
         "" if code == 200 else str(out.get("detail") or code))
    if code != 200:
        return finish(rows, a)

    code, out = api.call("GET", "/api/teams")
    def norm(x):
        return "".join(c if c.isalnum() else "_" for c in str(x).lower()).strip("_")
    team = next((x for x in out.get("teams", []) if norm(x.get("name")) == norm(a.team)), None)
    step("Find the team", OK if team else FAIL, 0.0,
         a.team if team else "no team with that name; names: " + ", ".join(x["name"] for x in out.get("teams", [])[:8]))
    if not team:
        return finish(rows, a)
    tid = team["id"]

    t = time.time()
    code, out = api.call("POST", f"/api/teams/{tid}/webhook/rotate", {})
    token = out.get("token", "")
    step("Make a webhook token for Dify", OK if token else FAIL, time.time() - t,
         "token created (the previous one no longer works)" if token else str(out))
    t = time.time()
    code, out = api.call("GET", f"/api/teams/{tid}/webhook/dify-tool")
    ok = code == 200 and "ask_team" in json.dumps(out)
    step("Dify tool description for the team", OK if ok else FAIL, time.time() - t,
         "operation ask_team present" if ok else str(out)[:120])

    standalone = None
    if token:
        t = time.time()
        code, out = api.call("POST", f"/api/teams/{tid}/webhook/ask", {"message": a.ask, "wait": a.wait},
                             headers={"Authorization": "Bearer " + token}, timeout=a.wait + 30)
        standalone = time.time() - t
        ok = code == 200 and out.get("finished") and out.get("answer")
        step("Standalone: ask the team directly (what a Dify tool call does)", OK if ok else FAIL, standalone,
             f"status {out.get('status')}, {len(out.get('answer') or '')} characters" if code == 200 else str(out)[:120])

    if not a.dify_url:
        step("Dify steps", SKIP, 0.0, "no --dify-url given")
        return finish(rows, a)

    if a.app_key:
        t = time.time()
        code, out = api.call("POST", "/api/mcp/dify/check",
                             {"url": a.dify_url, "kind": "dify", "header_value": a.app_key})
        ok = code == 200 and out.get("ok")
        detail = (f"{out.get('name') or 'app'}: {out.get('mode')}, inputs "
                  f"{[i['name'] for i in out.get('inputs', [])] or 'none'}") if ok else str(out.get("problem") or out)[:160]
        step("Dify app: address and key", OK if ok else FAIL, time.time() - t, detail)
        if ok:
            t = time.time()
            code, out = api.call("POST", "/api/mcp/servers",
                                 {"name": "demo_app", "url": a.dify_url, "kind": "dify", "header_value": a.app_key})
            if code == 400 and "already" in str(out):
                _, lst = api.call("GET", "/api/mcp/servers")
                sid = next((s["id"] for s in lst["servers"] if s["name"] == "demo_app"), "")
                code, out = api.call("POST", f"/api/mcp/servers/{sid}/refresh", {})
            tools = [x["full_name"] for x in out.get("tools", [])]
            good = code in (200, 201) and not out.get("last_error") and tools
            step("Dify app as a team tool (connector demo_app)", OK if good else FAIL, time.time() - t,
                 ", ".join(tools) if good else str(out.get("last_error") or out)[:160])
    else:
        step("Dify app steps", SKIP, 0.0, "no --app-key given")

    if a.kb_key and a.kb_id:
        t = time.time()
        code, out = api.call("POST", "/api/mcp/servers",
                             {"name": "demo_kb", "url": a.dify_url, "kind": "dify_kb",
                              "dataset_id": a.kb_id, "header_value": a.kb_key})
        if code == 400 and "already" in str(out):
            _, lst = api.call("GET", "/api/mcp/servers")
            sid = next((s["id"] for s in lst["servers"] if s["name"] == "demo_kb"), "")
            code, out = api.call("POST", f"/api/mcp/servers/{sid}/refresh", {})
        tools = [x["full_name"] for x in out.get("tools", [])]
        good = code in (200, 201) and not out.get("last_error") and tools
        step("Dify knowledge base as a team tool (connector demo_kb)", OK if good else FAIL, time.time() - t,
             ", ".join(tools) if good else str(out.get("last_error") or out)[:160])
    else:
        step("Dify knowledge base steps", SKIP, 0.0, "needs --kb-key and --kb-id")

    if a.front_key:
        try:
            ans, secs = dify_stream(a.dify_url, a.front_key, a.ask)
            extra = f", {secs - standalone:+.1f}s versus standalone" if standalone else ""
            step("Through Dify: the front-door chatflow asks the team", OK if ans else FAIL, secs,
                 f"{len(ans)} characters{extra}")
        except Exception as e:  # report, do not crash
            step("Through Dify: the front-door chatflow asks the team", FAIL, 0.0, str(e)[:160])
    else:
        step("Through Dify: front-door chatflow", SKIP, 0.0, "no --front-key given")
    return finish(rows, a)


def finish(rows, a) -> int:
    lines = ["# AgentForge + Dify check", "",
             f"Run at {time.strftime('%Y-%m-%d %H:%M:%S')} against {a.agentforge}"
             + (f" and {a.dify_url}" if a.dify_url else ""), "",
             "| Step | Result | Seconds | Detail |", "|---|---|---|---|"]
    for name, status, secs, detail in rows:
        lines.append(f"| {name} | {status} | {secs:.1f} | {str(detail).replace('|', '/')} |")
    bad = [r for r in rows if r[1] == FAIL]
    lines += ["", f"{sum(1 for r in rows if r[1] == OK)} passed, {len(bad)} failed, "
                  f"{sum(1 for r in rows if r[1] == SKIP)} skipped."]
    text = "\n".join(lines)
    print("\n" + text)
    if a.report:
        with open(a.report, "w", encoding="utf-8") as f:
            f.write(text + "\n")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
