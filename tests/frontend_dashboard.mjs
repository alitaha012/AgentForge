import fs from "node:fs";
import { JSDOM } from "jsdom";

const ROOT = process.argv[2] || "frontend";
let pass = 0, fail = 0;

function check(what, got, want) {
  const ok = JSON.stringify(got) === JSON.stringify(want);
  if (ok) { pass++; console.log(`  [PASS] ${what}`); }
  else { fail++; console.log(`  [FAIL] ${what}\n         want ${JSON.stringify(want)}\n          got ${JSON.stringify(got)}`); }
}

const dom = new JSDOM("<!doctype html><div id=chat></div>",
                      { url: "http://localhost", runScripts: "dangerously" });
const { window } = dom;

function inject(code) {
  const el = window.document.createElement("script");
  el.textContent = code;
  window.document.body.appendChild(el);
}
function ev(expr) {
  inject("window.__v = (" + expr + ")");
  return window.__v;
}

window.$ = (id) => window.document.getElementById(id);

let apiResponses = {};
let jpostCalls = [];
let jpostResponse = { ok: true };
window.api = async (path) => ({ json: async () => apiResponses[path] || {} });
window.jpost = async (path, body) => {
  jpostCalls.push({ path, body });
  return jpostResponse;
};

inject(fs.readFileSync(ROOT + "/js/core/dom.js", "utf8"));
inject(fs.readFileSync(ROOT + "/js/features/admin.js", "utf8"));
inject(fs.readFileSync(ROOT + "/js/features/dashboard.js", "utf8"));

const { shouldPollRuns, runDuration, fmtDuration, traceRowToEvent,
        dashTraceHtml, dashRowHtml, fmtRunCost, fmtTokenCount } = window;

async function tick() { await new Promise(res => setTimeout(res, 0)); }


console.log("\n=== deciding whether to keep polling ===");

check("no runs means nothing to poll for",
  shouldPollRuns([]), false);
check("every run finished means stop polling",
  shouldPollRuns([{ status: "done" }, { status: "failed" }]), false);
check("one still-running run means keep polling",
  shouldPollRuns([{ status: "done" }, { status: "running" }]), true);
check("a missing list is treated as no runs",
  shouldPollRuns(undefined), false);


console.log("\n=== run duration and formatting ===");

check("a finished run uses its finished timestamp",
  runDuration({ created: 100, finished: 142 }, 9999), 42);
check("a still-running run uses now as the end",
  runDuration({ created: 100 }, 160), 60);
check("no run at all is zero duration",
  runDuration(null, 160), 0);
check("duration never goes negative",
  runDuration({ created: 500, finished: 100 }, 9999), 0);

check("under a minute is shown in seconds",
  fmtDuration(42), "42s");
check("under an hour is minutes and seconds",
  fmtDuration(125), "2m 5s");
check("an hour or more is hours and minutes",
  fmtDuration(3725), "1h 2m");
check("a missing duration is zero seconds",
  fmtDuration(undefined), "0s");


console.log("\n=== rendering a run's trace ===");

check("a trace row becomes a plain event",
  traceRowToEvent({ kind: "tool_call", agent: "writer", detail: "reading a file", ts: 1 }),
  { kind: "tool_call", agent: "writer", text: "reading a file", ts: 1 });

check("no rows yet says so",
  dashTraceHtml([]), `<div class="empty">Nothing recorded for this run yet.</div>`);
check("no rows at all (undefined) says so too",
  dashTraceHtml(undefined), `<div class="empty">Nothing recorded for this run yet.</div>`);

{
  const html = dashTraceHtml([{ kind: "final", agent: "lead", detail: "All done.", ts: 1 }]);
  check("a trace row's kind becomes a class",
    html.includes('class="ev final"'), true);
  check("a trace row names its agent",
    html.includes("final · lead"), true);
  check("a trace row shows its detail text",
    html.includes("All done."), true);
}

{
  const html = dashTraceHtml([{ kind: "plan", agent: null, detail: "Plan laid out.", ts: 1 }]);
  check("a trace row with no agent omits the separator",
    html.includes("plan · "), false);
}

{
  const long = "x".repeat(400);
  const html = dashTraceHtml([{ kind: "tool_result", agent: "a", detail: long, ts: 1 }]);
  check("long detail text is trimmed to 300 characters",
    html.includes("x".repeat(301)), false);
}

{
  const html = dashTraceHtml([{ kind: "error", agent: "a", detail: "<script>bad</script>", ts: 1 }]);
  check("detail text is escaped",
    html.includes("<script>bad</script>"), false);
  check("the escaped form is present instead",
    html.includes("&lt;script&gt;"), true);
}


console.log("\n=== formatting a run's token/cost usage ===");

check("a run with no recorded tokens shows a dash",
  fmtRunCost({}), "—");
check("tokens under 1000 are shown as-is",
  fmtRunCost({ input_tokens: 400, output_tokens: 100 }), "500 tok");
check("tokens in the thousands get a K suffix",
  fmtRunCost({ input_tokens: 12000, output_tokens: 3100 }), "15.1K tok");
check("tokens in the millions get an M suffix",
  fmtRunCost({ input_tokens: 1200000, output_tokens: 300000 }), "1.5M tok");
check("a known cost is appended after the token count",
  fmtRunCost({ input_tokens: 100, output_tokens: 20,
               estimated_cost_usd: 0.04567, cost_status: "estimated" }),
  "120 tok · $0.05");
check("an unknown cost_status hides the cost, keeping the tokens",
  fmtRunCost({ input_tokens: 100, output_tokens: 20,
               estimated_cost_usd: 0.04, cost_status: "unknown" }),
  "120 tok");
check("a zero cost is not shown even with a known status",
  fmtRunCost({ input_tokens: 100, output_tokens: 20,
               estimated_cost_usd: 0, cost_status: "estimated" }),
  "120 tok");


console.log("\n=== rendering a run's row ===");

{
  const html = dashRowHtml({ id: "r1", team_name: "Acme", status: "running",
                              created: Date.now() / 1000 - 30, agent_calls: 3,
                              input_tokens: 12000, output_tokens: 3100,
                              estimated_cost_usd: 0.07, cost_status: "estimated",
                              message: "write me a report" });
  check("the row carries the run id for later lookup",
    html.includes('data-run="r1"'), true);
  check("the row shows the team name",
    html.includes(">Acme<"), true);
  check("the row shows a status pill",
    html.includes('class="pill-s running">running<'), true);
  check("the row shows the agent call count",
    html.includes(">3<"), true);
  check("the row shows the token/cost usage",
    html.includes(">15.1K tok · $0.07<"), true);
  check("the row shows the request text",
    html.includes("write me a report"), true);
}

{
  const html = dashRowHtml({ id: "r1b", created: 100, status: "done", message: "x" });
  check("a run with no usage recorded shows a dash in that column",
    html.includes(">—<"), true);
}

{
  const html = dashRowHtml({ id: "r2", team_name: null, status: null,
                              created: 100, finished: 100, agent_calls: 0, message: "" });
  check("a run with no team shows a dash",
    html.includes(">—<"), true);
  check("a run with no status is treated as done",
    html.includes('class="pill-s done">done<'), true);
}

{
  const long = "a".repeat(100);
  const html = dashRowHtml({ id: "r3", created: 100, finished: 100, message: long });
  check("a long request is trimmed to 70 characters",
    html.includes("a".repeat(71)), false);
}

{
  const html = dashRowHtml({ id: "r4", created: 100, status: "running", message: "x" });
  check("a running run shows a Stop button",
    html.includes('data-stop="r4"'), true);
}

{
  const html = dashRowHtml({ id: "r5", created: 100, status: "done", message: "x" });
  check("a finished run shows no Stop button",
    html.includes("data-stop"), false);
}

{
  const html = dashRowHtml({ id: "r6", created: 100, status: "cancelled", message: "x" });
  check("a cancelled run shows a cancelled pill",
    html.includes('class="pill-s cancelled">cancelled<'), true);
}

{
  const html = dashRowHtml({ id: "r7", created: 100, status: "interrupted", message: "x" });
  check("an interrupted run shows an interrupted pill",
    html.includes('class="pill-s interrupted">interrupted<'), true);
}


console.log("\n=== stopping a running run ===");

apiResponses["/api/runs"] = { runs: [{ id: "r1", team_name: "Acme",
  status: "running", created: Date.now() / 1000, agent_calls: 1, message: "go" }] };
jpostCalls = [];
jpostResponse = { ok: true };
await ev("loadDashboard()");
await tick();
{
  const btn = window.document.querySelector('[data-stop="r1"]');
  check("the running row renders a Stop button", btn !== null, true);
  btn.click();
  await tick();
  check("clicking Stop calls the cancel endpoint",
    jpostCalls.map(c => c.path), ["/api/runs/r1/cancel"]);
}
inject("dashStop();");

apiResponses["/api/runs"] = { runs: [{ id: "r2", team_name: "Acme",
  status: "running", created: Date.now() / 1000, agent_calls: 1, message: "go" }] };
jpostCalls = [];
jpostResponse = { ok: false, detail: "This run has already finished." };
await ev("loadDashboard()");
await tick();
{
  const btn = window.document.querySelector('[data-stop="r2"]');
  btn.click();
  await tick();
  check("a rejected cancel re-enables the button",
    btn.disabled, false);
  check("a rejected cancel restores the button label",
    btn.textContent, "Stop");
}
inject("dashStop();");


console.log("\n=== polling stops when nothing is running ===");

apiResponses["/api/runs"] = { runs: [{ id: "r1", status: "done", created: 1, finished: 2, agent_calls: 1 }] };
await ev("loadDashboard()");
await new Promise(res => setTimeout(res, 10));
check("a table of settled runs is rendered",
  window.document.getElementById("adm-runs") !== null, true);
check("polling does not continue once everything is settled",
  ev("dashPollTimer"), 0);

inject("dashStop();");


console.log(`\n${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
