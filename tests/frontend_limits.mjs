import fs from "node:fs";
import { JSDOM } from "jsdom";

const ROOT = process.argv[2] || "frontend";
let pass = 0, fail = 0;
function check(what, got, want) {
  const ok = JSON.stringify(got) === JSON.stringify(want);
  if (ok) { pass++; console.log(`  [PASS] ${what}`); }
  else { fail++; console.log(`  [FAIL] ${what}\n         want ${JSON.stringify(want)}\n          got ${JSON.stringify(got)}`); }
}

const html = `<!doctype html><button id="btn-limits"></button>
<div id="limits-pop" hidden><div id="lim-fields"></div><button id="lim-save"></button><span id="lim-note"></span></div>`;
const dom = new JSDOM(html, { url: "http://localhost", runScripts: "dangerously" });
const { window } = dom;
function inject(code) {
  const s = window.document.createElement("script");
  s.textContent = code;
  window.document.body.appendChild(s);
}
function ev(expr) { inject("window.__v = (" + expr + ")"); return window.__v; }
window.$ = (id) => window.document.getElementById(id);
window.el = (tag, text, cls) => { const e = window.document.createElement(tag); if (text !== undefined) e.textContent = text; if (cls) e.className = cls; return e; };
let popped = 0;
window.togglePop = () => { popped++; };

const view = (set = {}) => ({
  set: { max_run_seconds: 0, max_model_calls: 0, max_run_tokens: 0, max_run_cost_usd: 0, ...set },
  defaults: { max_run_seconds: 900, max_model_calls: 80, max_run_tokens: 0, max_run_cost_usd: 0 },
});
let calls = [], reply = view(), status = 200;
window.api = async (path, opt = {}) => {
  calls.push({ path, method: opt.method || "GET", body: opt.body ? JSON.parse(opt.body) : undefined });
  return { ok: status === 200, json: async () => reply };
};
window.activeTeam = "t1";
inject(fs.readFileSync(`${ROOT}/js/features/limits.js`, "utf8"));

console.log("== limits pane ==");
reply = view({ max_model_calls: 30 });
await ev("loadLimits()");
check("four fields drawn", window.document.querySelectorAll("#lim-fields input").length, 4);
check("saved value shown", window.$("lim-calls").value, "30");
check("unset shows 0", window.$("lim-tokens").value, "0");
check("default shown as text", window.$("lim-fields").textContent.includes("Default: 900"), true);
check("no limit wording for off defaults", window.$("lim-fields").textContent.includes("Default: no limit"), true);

calls = [];
window.$("lim-seconds").value = "120";
window.$("lim-cost").value = "1.5";
reply = view({ max_run_seconds: 120, max_run_cost_usd: 1.5 });
await ev("saveLimits()");
await new Promise(r => setTimeout(r, 20));
const put = calls.find(c => c.method === "PUT");
check("PUT to the limits endpoint", put && put.path, "/api/teams/t1/limits");
check("body carries all four numbers", put && put.body,
  { max_run_seconds: 120, max_model_calls: 30, max_run_tokens: 0, max_run_cost_usd: 1.5 });
check("confirmation shown", window.$("lim-note").textContent.startsWith("Saved"), true);

window.$("lim-seconds").value = "abc";
calls = [];
await ev("saveLimits()");
await new Promise(r => setTimeout(r, 20));
check("junk input becomes 0, not NaN", calls.find(c => c.method === "PUT").body.max_run_seconds, 0);

window.activeTeam = null;
await ev("loadLimits()");
check("no team disables save", window.$("lim-save").disabled, true);

popped = 0;
await ev("(window.activeTeam = 't1', openLimitsPop())");
check("opens the pane", popped, 1);

console.log(`\n${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
