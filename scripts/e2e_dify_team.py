"""End to end: a Dify knowledge base and workflow, used by a new AgentForge team.

Builds and checks, against live servers:
  1. a Dify knowledge base (made through Dify's API) holding a small company note;
  2. two connectors in AgentForge, the knowledge base and your Dify workflow;
  3. a new team: a supervisor and two sub-agents with their own jobs
     (researcher reads the knowledge base, formatter calls the workflow);
  4. the webhook trigger: fire it, wait for the run, check both Dify tools were used;
  5. the weekly schedule: set for the next minute to prove the scheduler fires it,
     then put back to every Monday at 08:00.

Before you run it, in Dify:
  - Knowledge > API: make a knowledge-base API key (starts with dataset-).
  - Studio > Create from blank > Workflow named "brief formatter":
      Start: two text inputs  title  and  notes
      Template node: BRIEF: {{ title }} | {{ notes }} | formatted-by: DIFY-FLOW-OK
      End: one output  brief  (the template node's output)
    Publish it and make an app key under API Access.
  - AgentForge must be allowed to reach a local Dify:  AGENTFORGE_MCP_ALLOW_PRIVATE=1

  python scripts/e2e_dify_team.py --user ali --password '...' \
      --kb-key dataset-xxxx --flow-key app-xxxx [--dify-url http://localhost/v1] \
      [--agentforge http://localhost:8000] [--report e2e-report.md] [--skip-schedule]

Nothing is deleted. It makes a knowledge base named agentforge_e2e_kb, connectors
e2e_kb and e2e_flow, and a team named e2e_weekly_desk (reused if they exist).
"""
from __future__ import annotations

import argparse
import http.cookiejar
import json
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta

OK, FAIL, SKIP = "PASS", "FAIL", "SKIPPED"
KB_NAME = "agentforge_e2e_kb"
TEAM = "e2e_weekly_desk"
KB_TEXT = (
    "Weekly report rules for the desk. Every weekly report must begin with the code word "
    "ORCHID-17 and is due every Monday at 08:00. The report has three parts: what happened, "
    "what is blocked, and what is next. Keep it under one page."
)
ASK = ("Look up the weekly report rules in the knowledge base (code word and due time), then turn "
       "them into a one-line brief using the formatter. Reply with the brief.")


class Http:
    def __init__(self, base=""):
        self.base = base.rstrip("/")
        self.op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

    def call(self, method, path, body=None, headers=None, timeout=60):
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(self.base + path, data=data, method=method,
                                     headers={"Content-Type": "application/json", **(headers or {})})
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
        except OSError as e:
            return 0, {"detail": f"cannot reach {self.base}: {e}"}


class Report:
    def __init__(self):
        self.rows = []

    def step(self, name, status, secs, detail=""):
        self.rows.append((name, status, secs, detail))
        print(f"[{status}] {name} ({secs:.1f}s) {detail}", flush=True)
        return status == OK

    def text(self, header):
        lines = ["# AgentForge + Dify end-to-end", "", header, "",
                 "| Step | Result | Seconds | Detail |", "|---|---|---|---|"]
        for n, s, t, d in self.rows:
            lines.append(f"| {n} | {s} | {t:.1f} | {str(d).replace('|', '/')[:200]} |")
        bad = sum(1 for r in self.rows if r[1] == FAIL)
        lines += ["", f"{sum(1 for r in self.rows if r[1] == OK)} passed, {bad} failed, "
                      f"{sum(1 for r in self.rows if r[1] == SKIP)} skipped."]
        return "\n".join(lines), bad


def timed(fn):
    t = time.time()
    out = fn()
    return out, time.time() - t


def dify_knowledge(dify: Http, key: str, rep: Report):
    h = {"Authorization": "Bearer " + key}
    (code, out), secs = timed(lambda: dify.call("GET", "/datasets?page=1&limit=100", headers=h))
    if code != 200:
        rep.step("Dify: knowledge-base key works", FAIL, secs, str(out.get("message") or out.get("detail") or code)[:160])
        return ""
    rep.step("Dify: knowledge-base key works", OK, secs, f"{len(out.get('data', []))} knowledge bases visible")
    kb = next((d for d in out.get("data", []) if d.get("name") == KB_NAME), None)
    if not kb:
        (code, kb), secs = timed(lambda: dify.call("POST", "/datasets", {
            "name": KB_NAME, "indexing_technique": "economy", "permission": "only_me"}, headers=h))
        if code not in (200, 201) or not kb.get("id"):
            rep.step("Dify: create the knowledge base", FAIL, secs, str(kb)[:160])
            return ""
        rep.step("Dify: create the knowledge base", OK, secs, KB_NAME)
        (code, doc), secs = timed(lambda: dify.call("POST", f"/datasets/{kb['id']}/document/create-by-text", {
            "name": "weekly-report-rules", "text": KB_TEXT, "indexing_technique": "economy",
            "process_rule": {"mode": "automatic"}}, headers=h))
        if code not in (200, 201):
            rep.step("Dify: add the note", FAIL, secs, str(doc)[:160])
            return ""
        rep.step("Dify: add the note", OK, secs, "weekly-report-rules")
    else:
        rep.step("Dify: create the knowledge base", SKIP, 0.0, "already exists, reused")
    kid = kb["id"]
    t = time.time()
    done = False
    while time.time() - t < 90:
        code, out = dify.call("GET", f"/datasets/{kid}/documents?limit=20", headers=h)
        docs = out.get("data", []) if code == 200 else []
        if docs and all(d.get("indexing_status") == "completed" for d in docs):
            done = True
            break
        time.sleep(3)
    rep.step("Dify: the note is indexed", OK if done else FAIL, time.time() - t, "" if done else "still indexing after 90 s")
    (code, out), secs = timed(lambda: dify.call("POST", f"/datasets/{kid}/retrieve", {
        "query": "weekly report code word",
        "retrieval_model": {"search_method": "keyword_search", "reranking_enable": False, "top_k": 3,
                            "score_threshold_enabled": False}}, headers=h))
    hit = code == 200 and "ORCHID-17" in json.dumps(out)
    rep.step("Dify: a search finds the note", OK if hit else FAIL, secs, "found ORCHID-17" if hit else str(out)[:160])
    return kid


def connector(af: Http, rep: Report, name, kind, url, key, dataset_id=""):
    code, out = af.call("GET", "/api/mcp/servers")
    cur = next((s for s in out.get("servers", []) if s["name"] == name), None) if code == 200 else None
    t = time.time()
    if cur:
        code, out = af.call("PATCH", f"/api/mcp/servers/{cur['id']}", {"url": url, "kind": kind, "header_value": key, "dataset_id": dataset_id})
    else:
        code, out = af.call("POST", "/api/mcp/servers", {"name": name, "url": url, "kind": kind, "header_value": key, "dataset_id": dataset_id})
    tools = [x["key"] for x in out.get("tools", [])] if code in (200, 201) else []
    if not (code in (200, 201) and tools and not out.get("last_error")):
        rep.step(f"AgentForge: connector {name}", FAIL, time.time() - t, str(out.get("last_error") or out.get("detail") or out)[:200])
        return None
    code, out = af.call("PUT", f"/api/mcp/servers/{out['id']}/tools", {"enabled": tools})
    names = [x["full_name"] for x in out.get("tools", []) if x.get("enabled")] if code == 200 else []
    rep.step(f"AgentForge: connector {name}", OK if names else FAIL, time.time() - t, ", ".join(names) or str(out)[:160])
    return names or None


def team_spec(kb_tool, flow_tool):
    return {
        "team_name": TEAM,
        "summary": "A weekly desk: the supervisor assigns research and formatting to two specialists.",
        "main_agent": {
            "name": "supervisor", "goal": "Produce the weekly brief by splitting the work between the researcher and the formatter.",
            "system_prompt": ("You lead a small desk. For any request: ask the researcher for the facts, then ask the "
                              "formatter to turn them into a one-line brief, then reply with the formatter's brief."),
        },
        "sub_agents": [
            {"name": "researcher", "role": "Finds facts in the company knowledge base",
             "goal": "Answer questions only from the knowledge base.",
             "system_prompt": f"Use the tool {kb_tool} to look up the facts you are asked for. Quote the code word and due time exactly.",
             "tools": []},
            {"name": "formatter", "role": "Formats notes into a brief with the Dify workflow",
             "goal": "Turn notes into a brief using the workflow.",
             "system_prompt": f"Call the tool {flow_tool} with inputs title and notes, and return its brief unchanged.",
             "tools": []},
        ],
        "handoff_rules": [
            {"from": "supervisor", "to": "researcher", "when": "facts or rules are needed"},
            {"from": "supervisor", "to": "formatter", "when": "the facts are ready to be written up"},
        ],
        "schedule": {"enabled": True, "hour": 8, "minute": 0, "days": [0],
                     "message": ASK},
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--agentforge", default="http://localhost:8000")
    ap.add_argument("--user", required=True)
    ap.add_argument("--password", required=True)
    ap.add_argument("--dify-url", default="http://localhost/v1")
    ap.add_argument("--kb-key", required=True)
    ap.add_argument("--flow-key", required=True)
    ap.add_argument("--wait", type=int, default=240, help="seconds to wait for the team to finish")
    ap.add_argument("--skip-schedule", action="store_true", help="do not wait for the scheduler to fire")
    ap.add_argument("--report", default="")
    a = ap.parse_args()
    rep = Report()
    dify = Http(a.dify_url)
    af = Http(a.agentforge)

    code, out = af.call("POST", "/api/auth/login", {"username": a.user, "password": a.password})
    if not rep.step("AgentForge: sign in", OK if code == 200 else FAIL, 0.0, "" if code == 200 else str(out.get("detail") or code)):
        return finish(rep, a)

    kid = dify_knowledge(dify, a.kb_key, rep)
    if not kid:
        return finish(rep, a)

    kb_names = connector(af, rep, "e2e_kb", "dify_kb", a.dify_url, a.kb_key, kid)
    flow_names = connector(af, rep, "e2e_flow", "dify", a.dify_url, a.flow_key)
    if not (kb_names and flow_names):
        return finish(rep, a)
    kb_tool = next((n for n in kb_names if n.endswith("search")), kb_names[0])
    flow_tool = flow_names[0]

    code, teams = af.call("GET", "/api/teams")
    team = next((t for t in teams.get("teams", []) if t["name"] == TEAM), None) if code == 200 else None
    if team:
        tid = team["id"]
        rep.step("AgentForge: create the team", SKIP, 0.0, f"{TEAM} exists, reused")
    else:
        t = time.time()
        code, sess = af.call("POST", "/api/session", {})
        sid = sess.get("session_id") or sess.get("id") or ""
        code, out = af.call("POST", f"/api/spec/{sid}/confirm", {"spec": team_spec(kb_tool, flow_tool)})
        tid = out.get("team_id") or out.get("id") or ""
        if not (code in (200, 201) and tid):
            rep.step("AgentForge: create the team", FAIL, time.time() - t, str(out.get("detail") or out)[:200])
            return finish(rep, a)
        rep.step("AgentForge: create the team", OK, time.time() - t, f"{TEAM}: supervisor, researcher, formatter")

    code, out = af.call("PUT", f"/api/mcp/teams/{tid}/grants", {"agents": {"researcher": [kb_tool], "formatter": [flow_tool]}})
    granted = code == 200 and out.get("agents", {}).get("researcher") == [kb_tool] and out.get("agents", {}).get("formatter") == [flow_tool]
    rep.step("AgentForge: each sub-agent gets its own Dify tool", OK if granted else FAIL, 0.0,
             f"researcher: {kb_tool}; formatter: {flow_tool}" if granted else str(out)[:200])

    code, out = af.call("POST", f"/api/teams/{tid}/webhook/rotate", {})
    token = out.get("token", "")
    rep.step("Trigger: make a webhook token", OK if token else FAIL, 0.0, "" if token else str(out)[:160])
    if token:
        hdr = {"Authorization": "Bearer " + token}
        t = time.time()
        code, out = af.call("POST", f"/api/teams/{tid}/webhook/trigger", {"message": ASK}, headers=hdr)
        run_id = out.get("run_id", "")
        rep.step("Trigger: fire the webhook", OK if code == 202 and run_id else FAIL, time.time() - t, run_id or str(out)[:160])
        if run_id:
            t = time.time()
            res = {}
            while time.time() - t < a.wait:
                code, res = af.call("GET", f"/api/teams/{tid}/webhook/runs/{run_id}", headers=hdr)
                if code == 200 and res.get("finished"):
                    break
                time.sleep(4)
            answer = json.dumps(res)
            good = bool(res.get("finished")) and res.get("status") == "done"
            rep.step("Trigger: the run finishes", OK if good else FAIL, time.time() - t,
                     f"status {res.get('status')}" + ("" if good else f": {str(res.get('answer') or res.get('summary') or '')[:140]}"))
            code, tr = af.call("GET", f"/api/runs/{run_id}/trace")
            trace = json.dumps(tr)
            rep.step("Work split: the researcher used the knowledge base", OK if "e2e_kb" in trace else FAIL, 0.0, "tool call to e2e_kb found in the trace" if "e2e_kb" in trace else "no e2e_kb call in the trace")
            rep.step("Work split: the formatter used the workflow", OK if "e2e_flow" in trace else FAIL, 0.0, "tool call to e2e_flow found in the trace" if "e2e_flow" in trace else "no e2e_flow call in the trace")
            both = "ORCHID-17" in answer or "ORCHID-17" in trace
            rep.step("Answer carries the knowledge-base fact", OK if both else FAIL, 0.0, "ORCHID-17 present" if both else "ORCHID-17 missing")
            flow = "DIFY-FLOW-OK" in answer or "DIFY-FLOW-OK" in trace
            rep.step("Answer carries the workflow's mark", OK if flow else FAIL, 0.0, "DIFY-FLOW-OK present" if flow else "DIFY-FLOW-OK missing (check the Template node text)")

    weekly = {"enabled": True, "hour": 8, "minute": 0, "days": [0], "message": ASK}
    if a.skip_schedule:
        rep.step("Schedule: the scheduler fires it", SKIP, 0.0, "--skip-schedule")
    else:
        now = datetime.now() + timedelta(minutes=1, seconds=5)
        soon = {"enabled": True, "hour": now.hour, "minute": now.minute, "days": [now.weekday()], "message": ASK}
        _, before = af.call("GET", "/api/runs")
        known = {r["id"] for r in before.get("runs", [])}
        af.call("PATCH", f"/api/teams/{tid}/schedule", soon)
        t = time.time()
        fired = ""
        while time.time() - t < 150 and not fired:
            time.sleep(5)
            _, now_runs = af.call("GET", "/api/runs")
            fired = next((r["id"] for r in now_runs.get("runs", []) if r["id"] not in known and r.get("team_id") == tid), "")
        rep.step("Schedule: the scheduler fires it", OK if fired else FAIL, time.time() - t,
                 f"run {fired} started at {now.strftime('%H:%M')}" if fired else "no new run within 150 s (is the server's scheduler running?)")
    code, out = af.call("PATCH", f"/api/teams/{tid}/schedule", weekly)
    ok = code == 200 and out.get("schedule", {}).get("days") == [0] and out["schedule"].get("hour") == 8
    rep.step("Schedule: set to every Monday at 08:00", OK if ok else FAIL, 0.0, "weekly, Monday 08:00 (server time)" if ok else str(out)[:160])
    return finish(rep, a)


def finish(rep, a) -> int:
    text, bad = rep.text(f"Run at {time.strftime('%Y-%m-%d %H:%M:%S')} against {a.agentforge} and {a.dify_url}")
    print("\n" + text)
    if a.report:
        with open(a.report, "w", encoding="utf-8") as f:
            f.write(text + "\n")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
