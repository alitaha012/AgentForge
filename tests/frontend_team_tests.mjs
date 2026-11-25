import fs from "node:fs";
import { JSDOM } from "jsdom";

const ROOT = process.argv[2] || "frontend";
let pass = 0, fail = 0;
function check(what, got, want) {
  const ok = JSON.stringify(got) === JSON.stringify(want);
  if (ok) { pass++; console.log(`  [PASS] ${what}`); }
  else { fail++; console.log(`  [FAIL] ${what}\n         want ${JSON.stringify(want)}\n          got ${JSON.stringify(got)}`); }
}

const html = `<!doctype html><button id="btn-tests"></button>
<div id="tests-pop" hidden>
  <span id="tst-status"></span><div id="tst-list"></div>
  <button id="tst-run"></button><button id="tst-stop" hidden></button><div id="tst-results"></div>
  <input id="tst-name"><textarea id="tst-message"></textarea><textarea id="tst-criteria"></textarea>
  <select id="tst-attempts"><option value="1">1</option><option value="3" selected>3</option></select>
  <span id="tst-note"></span><button id="tst-add"></button><button id="tst-from-run"></button>
  <div id="ver-list"></div>
  <input type="checkbox" id="tsch-on"><input id="tsch-time"><div id="tsch-days"></div><select id="tsch-notify"></select><span id="tsch-note"></span><button id="tsch-save"></button></div><div id="crew"></div><span id="right-tag"></span>`;
const dom = new JSDOM(html, { url: "http://localhost", runScripts: "dangerously" });
const { window } = dom;
function inject(code) {
  const el = window.document.createElement("script");
  el.textContent = code;
  window.document.body.appendChild(el);
}
function ev(expr) { inject("window.__v = (" + expr + ")"); return window.__v; }
window.$ = (id) => window.document.getElementById(id);

let apiRes = {}, apiCalls = [];
window.api = async (path, opt) => { apiCalls.push({ path, method: (opt && opt.method) || "GET" });
  if (apiRes instanceof Error) throw apiRes; return { json: async () => apiRes[path] ?? {} }; };
let posts = [], postRes = {};
window.jpost = async (path, body) => { posts.push({ path, body }); if (postRes instanceof Error) throw postRes; return postRes; };
window.togglePop = () => {};
window.activeTeam = "t1";
let crewLoads = 0;
inject("var lastRunId = '';");
inject(fs.readFileSync(ROOT + "/js/features/teams.js", "utf8"));
const tick = () => new Promise(r => setTimeout(r, 10));

console.log("\n=== listing tests ===");
const run1 = { id: "r1", status: "done", summary: { cases: 2, passed: 1, failed: 1, cost: 0.0123, seconds: 40,
  regressions: ["greets"], fixed: ["math"] },
  results: [
    { name: "greets", passed: false, passes: 1, needed: 2, attempts: [
      { error: null, criteria: [{ criterion: "contains: hi", ok: false, detail: "not in the answer" }] },
      { error: "the run ended as failed", criteria: [] }] },
    { name: "math", passed: true, passes: 1, needed: 1, attempts: [{ criteria: [{ criterion: "x", ok: true, detail: "" }] }] }] };
apiRes = {
  "/api/teams/t1/tests": { cases: [{ id: "c1", name: "greets <b>", criteria: ["a", "b"], attempts: 3 }],
    runs: [{ id: "r1", summary: run1.summary }], active: null },
  "/api/teams/t1/tests/runs/r1": run1,
  "/api/teams/t1/versions": { versions: [{ version: 2, created: 1700000000, note: "tested" }, { version: 1, created: 1690000000, note: "" }], current: 2 }
};
await ev("loadTests()");
await tick();
check("cases are listed with their size", window.$("tst-list").textContent.includes("greets <b> · 2 check(s) · 3 tries"), true);
check("names are text, not markup", window.$("tst-list").querySelector("b"), null);
check("the status summarises the last run", window.$("tst-status").textContent, "1 test(s) · last run: 1/2 passed");
check("the run button is enabled with tests and nothing running", window.$("tst-run").disabled, false);
const res = window.$("tst-results").textContent;
check("the score, cost and time are shown", res.includes("1/2 passed · $0.0123 · 40s"), true);
check("regressions and fixes are named", [res.includes("Got worse: greets"), res.includes("Got better: math")], [true, true]);
check("a failing test shows why", [res.includes("contains: hi — not in the answer"), res.includes("the run ended as failed")], [true, true]);
check("a passing test shows no reasons", res.includes("✗ x"), false);
check("versions list marks the current one", window.$("ver-list").textContent.includes("v2 (current)"), true);
check("only older versions can be restored", window.$("ver-list").querySelectorAll("button").length, 1);

console.log("\n=== empty team ===");
ev("renderCases({cases:[], runs:[], active:null})");
check("an empty team says how to start", window.$("tst-status").textContent, "No tests yet — save a run below, or add one");
check("nothing to run", window.$("tst-run").disabled, true);
window.activeTeam = null;
await ev("loadTests()");
check("no team clears the lists", window.$("tst-list").textContent, "");
window.activeTeam = "t1";

console.log("\n=== adding and saving tests ===");
window.$("tst-name").value = " greets ";
window.$("tst-message").value = "hello";
window.$("tst-criteria").value = "contains: hi\n\n  Is friendly  \n";
posts = []; postRes = { id: "c2" };
await ev("addTestCase()");
await tick();
check("a test is posted with trimmed fields and chosen tries", posts[0],
  { path: "/api/teams/t1/tests/cases", body: { name: "greets", message: "hello", criteria: ["contains: hi", "Is friendly"], attempts: 3 } });
check("the form clears after saving", [window.$("tst-name").value, window.$("tst-criteria").value], ["", ""]);
postRes = new Error("Add at least one thing the answer must satisfy. (400)");
await ev("addTestCase()");
await tick();
check("a refused test shows the reason", window.$("tst-note").textContent, "Add at least one thing the answer must satisfy. (400)");
check("the add button comes back", window.$("tst-add").disabled, false);

posts = [];
await ev("saveRunAsTest()");
check("saving with no run yet explains itself", [posts.length, window.$("tst-note").textContent.startsWith("Run the team once")], [0, true]);
inject("lastRunId = 'run9';");
postRes = { default_criteria: true };
await ev("saveRunAsTest()");
await tick();
check("the last run is saved with the typed criteria", posts[0], { path: "/api/teams/t1/tests/cases/from-run", body: { run_id: "run9", criteria: [], attempts: 3 } });
check("a general-check save says so", window.$("tst-note").textContent.startsWith("Saved with a general check"), true);

apiCalls = [];
await ev('deleteTestCase("c1")');
await tick();
check("deleting calls DELETE on that test", apiCalls[0], { path: "/api/teams/t1/tests/cases/c1", method: "DELETE" });

console.log("\n=== running ===");
posts = [];
postRes = { test_run_id: "r2", runs: 4 };
apiRes["/api/teams/t1/tests/runs/r2"] = { id: "r2", status: "running", summary: {}, results: [{ name: "a", attempts: [], passes: 0, needed: 1, passed: false }] };
await ev("runTests()");
await tick();
check("run posts to the run endpoint", posts[0].path, "/api/teams/t1/tests/run");
check("progress is shown while running", window.$("tst-results").textContent.startsWith("Running… 1 test(s) started"), true);
check("stop appears while running", window.$("tst-stop").hidden, false);
apiRes["/api/teams/t1/tests/runs/r2"] = Object.assign({}, run1, { id: "r2" });
await new Promise(r => setTimeout(r, 2100));
check("when it finishes the stop button hides and run is enabled again", [window.$("tst-stop").hidden, window.$("tst-run").disabled], [true, false]);
check("the final score replaces the progress", window.$("tst-results").textContent.includes("1/2 passed"), true);
posts = [];
window.$("tst-stop").dataset.id = "r2";
postRes = {};
await ev("stopTests()");
await tick();
check("stop posts to that run", posts[0].path, "/api/teams/t1/tests/runs/r2/stop");
postRes = new Error("The tests are already running for this team. (409)");
window.$("tst-run").disabled = false;
await ev("runTests()");
await tick();
check("a refused run shows why and re-enables the button", [window.$("tst-note").textContent, window.$("tst-run").disabled], ["The tests are already running for this team. (409)", false]);

console.log("\n=== versions ===");
posts = []; postRes = {}; apiCalls = [];
apiRes["/api/teams/t1"] = { spec: { sub_agents: [] } };
await ev("restoreVersion(1)");
await tick();
check("restore posts to that version", posts[0].path, "/api/teams/t1/versions/1/restore");
check("the team view is refreshed", apiCalls.some(c => c.path === "/api/teams/t1"), true);

console.log(`\n${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
