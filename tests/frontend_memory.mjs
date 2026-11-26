import fs from "node:fs";
import { JSDOM } from "jsdom";

const ROOT = process.argv[2] || "frontend";
let pass = 0, fail = 0;
function check(what, got, want) {
  const ok = JSON.stringify(got) === JSON.stringify(want);
  if (ok) { pass++; console.log(`  [PASS] ${what}`); }
  else { fail++; console.log(`  [FAIL] ${what}\n         want ${JSON.stringify(want)}\n          got ${JSON.stringify(got)}`); }
}

const html = `<!doctype html><button id="btn-memory"></button>
<div id="memory-pop" hidden><input type="checkbox" id="mem-on"><div id="mem-list"></div>
<span id="mem-count"></span><input id="mem-new"><button id="mem-add"></button>
<button id="mem-clear" hidden>Clear all notes</button><span id="mem-note"></span></div>`;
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

let data = { enabled: true, max_notes: 40, max_len: 300, notes: [] };
let calls = [], respond = {};
window.api = async (path, opt = {}) => {
  calls.push({ path, method: opt.method || "GET", body: opt.body ? JSON.parse(opt.body) : undefined });
  if (respond.error) throw respond.error;
  if (!opt.method) return { json: async () => data };
  return { json: async () => respond[opt.method] || {} };
};
window.togglePop = () => { window.__popped = true; };
window.activeTeam = "t1";
inject(fs.readFileSync(ROOT + "/js/features/memory.js", "utf8"));
const tick = () => new Promise(r => setTimeout(r, 10));

console.log("\n=== listing ===");
data.notes = [
  { id: "n1", text: "Reports go in <b>Word</b>", source: "user" },
  { id: "n2", text: "Client likes short emails", source: "agent" },
];
await ev("loadMemory()");
await tick();
const list = window.$("mem-list");
check("each note is shown", [...list.querySelectorAll(".mem-text")].map(e => e.textContent),
  ["Reports go in <b>Word</b>", "Client likes short emails"]);
check("notes are text, not markup", list.querySelector(".mem-text b"), null);
check("who wrote each note is shown", [...list.querySelectorAll(".mem-src")].map(e => e.textContent), ["you", "team"]);
check("the count is shown", window.$("mem-count").textContent, "2 of 40 notes");
check("the switch shows the team's setting", window.$("mem-on").checked, true);
check("clearing is offered once there are notes", window.$("mem-clear").hidden, false);

console.log("\n=== adding ===");
calls = [];
window.$("mem-new").value = "  Use metric units ";
respond = { POST: { note: { id: "n3" } } };
await ev("addMemory()");
check("a note is posted trimmed", calls[0], { path: "/api/teams/t1/memory", method: "POST", body: { text: "Use metric units" } });
check("the box is emptied and the list reloaded", [window.$("mem-new").value, calls[1].method], ["", "GET"]);
calls = [];
window.$("mem-new").value = "dup";
respond = { POST: { detail: "Write something new to remember." } };
await ev("addMemory()");
check("a refusal is explained", window.$("mem-note").textContent, "Write something new to remember.");
check("what was typed is kept", window.$("mem-new").value, "dup");
calls = [];
window.$("mem-new").value = "   ";
await ev("addMemory()");
check("an empty box posts nothing", calls.length, 0);

console.log("\n=== editing and removing ===");
await ev("loadMemory()");
await tick();
window.$("mem-list").querySelectorAll(".mem-note")[1].querySelector("button").click();
const input = window.$("mem-list").querySelector("input");
check("edit swaps the text for a box holding it", input.value, "Client likes short emails");
input.value = "Client likes short, plain emails";
calls = []; respond = { PATCH: { note: { id: "n2" } } };
[...window.$("mem-list").querySelectorAll("button")].find(b => b.textContent === "Save").click();
await tick();
check("saving patches that note", calls[0], { path: "/api/teams/t1/memory/n2", method: "PATCH", body: { text: "Client likes short, plain emails" } });
await tick();
calls = []; respond = { DELETE: { ok: true } };
window.$("mem-list").querySelectorAll(".mem-note")[0].querySelectorAll("button")[1].click();
await tick();
check("remove deletes that note", calls[0], { path: "/api/teams/t1/memory/n1", method: "DELETE", body: {} });

console.log("\n=== clear all, switch, no team ===");
calls = [];
window.$("mem-clear").onclick = () => ev("clearMemory()");
window.$("mem-clear").click();
check("the first click only asks", [calls.length, window.$("mem-clear").textContent], [0, "Click again to remove every note"]);
window.$("mem-clear").click();
await tick();
check("the second click clears", calls[0], { path: "/api/teams/t1/memory", method: "DELETE", body: {} });
calls = [];
await ev("setMemoryOn(false)");
check("the switch is saved", calls[0], { path: "/api/teams/t1/memory/settings", method: "PUT", body: { enabled: false } });
check("switching off says what it means", window.$("mem-note").textContent.includes("will not read or add notes"), true);
window.activeTeam = "";
ev("renderMemory({enabled:true,notes:[],max_notes:40,max_len:300})");
check("without a team the controls are off and say why",
  [window.$("mem-add").disabled, window.$("mem-new").disabled, window.$("mem-list").textContent],
  [true, true, "Open a team to see what it remembers."]);
window.activeTeam = "t1";
respond = { error: new Error("offline") };
await ev("loadMemory()");
check("a failed load shows the reason", window.$("mem-note").textContent, "offline");
ev("openMemoryPop()");
check("the pane opens through the shared opener", window.__popped, true);

console.log(`\n${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
