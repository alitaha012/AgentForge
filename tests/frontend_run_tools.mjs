import fs from "node:fs";
import { JSDOM } from "jsdom";

const ROOT = process.argv[2] || "frontend";
let pass = 0, fail = 0;
function check(what, got, want) {
  const ok = JSON.stringify(got) === JSON.stringify(want);
  if (ok) { pass++; console.log(`  [PASS] ${what}`); }
  else { fail++; console.log(`  [FAIL] ${what}\n         want ${JSON.stringify(want)}\n          got ${JSON.stringify(got)}`); }
}

const dom = new JSDOM("<!doctype html><div id=chat></div>", { url: "http://localhost", runScripts: "dangerously" });
const { window } = dom;
function inject(code) {
  const s = window.document.createElement("script");
  s.textContent = code;
  window.document.body.appendChild(s);
}
function ev(expr) { inject("window.__v = (" + expr + ")"); return window.__v; }
window.$ = (id) => window.document.getElementById(id);

const now = Date.now() / 1000;
const runs = [
  { id: "r2", team_id: "t1", team_name: "Sales", status: "done", created: now - 60, finished: now - 30, message: "report <b>Q3</b>", agent_calls: 3, replay_of: "r1" },
  { id: "r1", team_id: "t1", team_name: "Sales", status: "done", created: now - 600, finished: now - 560, message: "report Q3", agent_calls: 2 },
  { id: "r0", team_id: "t1", team_name: "Sales", status: "done", created: now - 3000, finished: now - 2990, message: "older", agent_calls: 1 },
];
const compare = {
  a: { id: "r1", status: "done", duration_s: 40, agent_calls: 2, tokens: 1500, cost_usd: 0.02, spec_version: 1, message: "report Q3", created: now - 600 },
  b: { id: "r2", status: "done", duration_s: 30, agent_calls: 3, tokens: 2500, cost_usd: 0, spec_version: 2, message: "report <b>Q3</b>", created: now - 60 },
  activity: [{ agent: "lead", kind: "delegate", a: 1, b: 2 }, { agent: "analyst", kind: "agent_result", a: 1, b: 1 }],
  only_in_a: [], only_in_b: ["lead → <i>check costs</i>"],
  answer_similarity: 0.5, same_answer: false,
  answer_diff: [{ op: " ", text: "Sales rose." }, { op: "-", text: "Costs fell." }, { op: "+", text: "Costs <b>rose</b>." }],
};
let responses = {};
let calls = [], posts = [], postRes = {};
window.api = async (path) => { calls.push(path); return { json: async () => responses[path] || {} }; };
window.jpost = async (path, body) => { posts.push({ path, body }); return postRes; };
responses["/api/runs"] = { runs };
responses["/api/runs/r1/trace"] = { trace: [{ kind: "final", agent: "lead", detail: "done", ts: now }] };
responses["/api/runs/r2/trace"] = { trace: [] };
responses["/api/runs/compare?a=r1&b=r2"] = compare;
responses["/api/teams/t1/versions"] = { versions: [{ version: 2, created: now - 100, note: "tweak" }, { version: 1, created: now - 900, note: "" }], current: 2 };

inject(fs.readFileSync(ROOT + "/js/core/dom.js", "utf8"));
inject(fs.readFileSync(ROOT + "/js/features/admin.js", "utf8"));
inject(fs.readFileSync(ROOT + "/js/features/dashboard.js", "utf8"));
const tick = () => new Promise(r => setTimeout(r, 10));

console.log("\n=== rows ===");
await ev("dashboardTick()");
await tick();
const table = window.$("adm-runs");
check("every run has a compare tick box", table.querySelectorAll(".cmp-pick").length, 3);
check("a replay is marked and its text is not markup",
  [table.querySelector('tr[data-run="r2"]').textContent.includes("↻ report <b>Q3</b>"), table.querySelector("td b")], [true, null]);
check("the compare bar is hidden until a run is ticked", window.$("cmp-bar").hidden, true);

console.log("\n=== picking two runs ===");
const box = id => table.querySelector(`[data-pick="${id}"]`);
box("r2").click();
check("one tick asks for another", window.$("cmp-bar").textContent.includes("Tick one more"), true);
check("there is nothing to compare yet", window.$("cmp-go"), null);
box("r1").click();
check("two ticks offer Compare", [window.$("cmp-bar").hidden, !!window.$("cmp-go")], [false, true]);
box("r0").click();
check("a third tick drops the earliest tick", [box("r2").checked, box("r1").checked, box("r0").checked], [false, true, true]);
box("r0").click();
box("r2").click();
check("ticking again rebuilds the pair", [box("r1").checked, box("r2").checked], [true, true]);
check("a tick does not open the run's trace", window.$("dash-trace").hidden, true);

console.log("\n=== comparing ===");
calls = [];
window.$("cmp-go").click();
await tick();
check("the older run is A and the newer is B", calls.includes("/api/runs/compare?a=r1&b=r2"), true);
const panel = window.$("dash-trace");
check("the figures table is shown", panel.textContent.includes("Run A") && panel.textContent.includes("Run B"), true);
check("changed rows are highlighted", panel.querySelectorAll(".cmp-panel tr.cmp-changed").length >= 3, true);
check("steps only one run took are listed as text",
  [panel.textContent.includes("lead → <i>check costs</i>"), panel.querySelector(".cmp-list i")], [true, null]);
check("the diff marks additions and removals",
  [panel.querySelectorAll(".cmp-diff .add").length, panel.querySelectorAll(".cmp-diff .del").length], [1, 1]);
check("answer text in the diff is not markup", panel.querySelector(".cmp-diff b"), null);
check("the similarity is stated", panel.textContent.includes("50% alike"), true);
check("identical answers are said to be identical",
  ev('dashCompareHtml({a:{},b:{},activity:[],answer_diff:[],same_answer:true})').includes("identical"), true);
responses["/api/runs/compare?a=r1&b=r2"] = { detail: "No such run." };
await ev("renderCompare()");
check("a refusal is shown, not a blank panel", panel.textContent.includes("No such run."), true);

console.log("\n=== replay ===");
box("r1").click();
window.$("adm-runs").querySelector('tr[data-run="r1"]').click();
await tick();
check("an opened run offers replay", [!!window.$("rp-now"), !!window.$("rp-edit"), window.$("rp-form").hidden], [true, true, true]);
posts = []; postRes = { run_id: "r9", replay_of: "r1" };
responses["/api/runs"] = { runs: [{ id: "r9", team_id: "t1", team_name: "Sales", status: "running", created: now, message: "report Q3", replay_of: "r1" }, ...runs] };
responses["/api/runs/r9/trace"] = { trace: [] };
window.$("rp-now").click();
await tick(); await tick();
check("replay posts an empty body, so the server repeats the request", posts[0], { path: "/api/runs/r1/replay", body: {} });
check("the old and new run are ticked, ready to compare",
  [...window.document.querySelectorAll(".cmp-pick:checked")].map(c => c.dataset.pick).sort(), ["r1", "r9"]);
check("the new run's trace is on screen", window.$("dash-trace").hidden, false);
window.clearTimeout(ev("dashPollTimer"));

console.log("\n=== replay with changes ===");
responses["/api/runs"] = { runs };
await ev("dashboardTick()");
await tick();
window.$("adm-runs").querySelector('tr[data-run="r1"]').click();
await tick();
window.$("rp-edit").click();
await tick(); await tick();
check("the form opens with the request filled in", [window.$("rp-form").hidden, window.$("rp-msg").value], [false, "report Q3"]);
check("saved versions can be chosen", [...window.$("rp-ver").options].map(o => o.value), ["", "2", "1"]);
window.$("rp-msg").value = "report Q3 in one line";
window.$("rp-msg").dispatchEvent(new window.Event("input"));
window.$("rp-ver").value = "1";
window.$("rp-ver").dispatchEvent(new window.Event("change"));
posts = []; postRes = { run_id: "r10", replay_of: "r1" };
window.$("rp-go").click();
await tick(); await tick();
check("the changed request and chosen version are sent",
  posts[0], { path: "/api/runs/r1/replay", body: { message: "report Q3 in one line", version: 1 } });
window.clearTimeout(ev("dashPollTimer"));

console.log("\n=== replay problems ===");
await ev("dashboardTick()");
await tick();
window.$("adm-runs").querySelector('tr[data-run="r1"]').click();
await tick();
posts = []; postRes = { detail: "That run's team no longer exists." };
window.$("rp-now").click();
await tick();
check("a refusal is shown beside the buttons and they come back",
  [window.$("rp-note").textContent, window.$("rp-now").disabled], ["That run's team no longer exists.", false]);
window.$("rp-edit").click();
await tick(); await tick();
window.$("rp-msg").value = "   ";
posts = [];
window.$("rp-go").click();
await tick();
check("an empty request is not sent", [posts.length, window.$("rp-note").textContent], [0, "Write a request to run."]);

console.log(`\n${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
