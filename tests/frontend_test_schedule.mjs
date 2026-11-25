import fs from "node:fs";
import { JSDOM } from "jsdom";

const ROOT = process.argv[2] || "frontend";
let pass = 0, fail = 0;
function check(what, got, want) {
  const ok = JSON.stringify(got) === JSON.stringify(want);
  if (ok) { pass++; console.log(`  [PASS] ${what}`); }
  else { fail++; console.log(`  [FAIL] ${what}\n         want ${JSON.stringify(want)}\n          got ${JSON.stringify(got)}`); }
}

const html = `<!doctype html><div id="tests-pop">
  <input type="checkbox" id="tsch-on"><input type="time" id="tsch-time" value="07:00">
  <div id="tsch-days"></div>
  <select id="tsch-notify"><option value="failures">f</option><option value="always">a</option></select>
  <span id="tsch-note"></span><button id="tsch-save"></button></div>`;
const dom = new JSDOM(html, { url: "http://localhost", runScripts: "dangerously" });
const { window } = dom;
function inject(code) {
  const s = window.document.createElement("script");
  s.textContent = code;
  window.document.body.appendChild(s);
}
function ev(expr) { inject("window.__v = (" + expr + ")"); return window.__v; }
window.$ = (id) => window.document.getElementById(id);

let apiRes = {}, patches = [], patchRes = {};
window.api = async (path) => { if (apiRes instanceof Error) throw apiRes; return { json: async () => apiRes[path] ?? {} }; };
window.jpatch = async (path, body) => { patches.push({ path, body }); if (patchRes instanceof Error) throw patchRes; return patchRes; };
window.jpost = async () => ({});
window.togglePop = () => {};
window.activeTeam = "t1";
inject("var lastRunId = '';");
inject(fs.readFileSync(ROOT + "/js/features/teams.js", "utf8"));
const tick = () => new Promise(r => setTimeout(r, 10));
const days = () => [...window.$("tsch-days").querySelectorAll("input")].map(i => i.checked);

console.log("\n=== loading the schedule ===");
apiRes = { "/api/teams/t1/tests/schedule": { enabled: true, hour: 6, minute: 5, days: [0, 2], notify: "always", delivery_configured: false } };
await ev("loadTestSchedule()");
await tick();
check("the checkbox shows it is on", window.$("tsch-on").checked, true);
check("the time is padded", window.$("tsch-time").value, "06:05");
check("the chosen days are ticked", days(), [true, false, true, false, false, false, false]);
check("the notify choice is shown", window.$("tsch-notify").value, "always");
check("it warns when no delivery URL is set", window.$("tsch-note").textContent.includes("No delivery URL"), true);

console.log("\n=== off and without a team ===");
ev("fillTestSchedule({enabled:false,hour:7,minute:0,days:[1],notify:'failures',delivery_configured:false})");
check("no warning while it is off", window.$("tsch-note").textContent, "");
window.activeTeam = null;
await ev("loadTestSchedule()");
check("no team resets to the default", [window.$("tsch-on").checked, days().every(Boolean)], [false, true]);
window.activeTeam = "t1";
apiRes = new Error("down");
await ev("loadTestSchedule()");
check("a failed load resets quietly", window.$("tsch-on").checked, false);
apiRes = {};

console.log("\n=== saving ===");
window.$("tsch-on").checked = true;
window.$("tsch-time").value = "21:30";
window.$("tsch-notify").value = "always";
window.$("tsch-days").querySelectorAll("input").forEach((i, n) => { i.checked = n < 5; });
patchRes = { enabled: true, hour: 21, minute: 30, days: [0, 1, 2, 3, 4], notify: "always", delivery_configured: true };
await ev("saveTestSchedule()");
check("the right body is sent",
  patches[0], { path: "/api/teams/t1/tests/schedule", body: { enabled: true, hour: 21, minute: 30, days: [0, 1, 2, 3, 4], notify: "always" } });
check("a success is confirmed", window.$("tsch-note").textContent, "Saved. The tests will run on schedule.");
check("the button is usable again", window.$("tsch-save").disabled, false);
patchRes = new Error("Add at least one test before scheduling them.");
await ev("saveTestSchedule()");
check("an error is shown as text", window.$("tsch-note").textContent, "Add at least one test before scheduling them.");
check("the button is usable after an error", window.$("tsch-save").disabled, false);

console.log(`\n${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
