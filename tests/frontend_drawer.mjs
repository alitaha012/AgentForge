import fs from "node:fs";
import { JSDOM } from "jsdom";

const ROOT = process.argv[2] || "frontend";
let pass = 0, fail = 0;
function check(what, got, want) {
  const ok = JSON.stringify(got) === JSON.stringify(want);
  if (ok) { pass++; console.log(`  [PASS] ${what}`); }
  else { fail++; console.log(`  [FAIL] ${what}\n         want ${JSON.stringify(want)}\n          got ${JSON.stringify(got)}`); }
}

const html = `<!doctype html><div id="runbar">
<button class="ghost" id="btn-schedule">Schedule</button><button class="ghost" id="btn-webhook">Webhook</button>
<button class="ghost" id="btn-approvals">Approvals</button><button class="ghost" id="btn-tests">Tests</button>
<button class="ghost" id="btn-connectors">Connectors</button><button class="ghost" id="btn-export">Download spec</button>
<button class="danger" id="btn-del-team">Delete team</button>
<button id="btn-settings" aria-expanded="false">Team settings</button></div>
<aside class="drawer" id="drawer"><h2 id="drawer-title"></h2><span id="drawer-sub"></span>
<button id="drawer-close"></button><div class="drawer-tabs"></div><div class="drawer-body"></div></aside>
<div class="pop" id="schedule-pop" hidden aria-label="x"></div><div class="pop" id="webhook-pop" hidden></div>
<div class="pop" id="approval-pop" hidden></div><div class="pop" id="tests-pop" hidden></div>
<div class="pop" id="connectors-pop" hidden></div><div class="pop" id="acct-menu" hidden></div>`;
const dom = new JSDOM(html, { url: "http://localhost", runScripts: "dangerously" });
const { window } = dom;
function inject(code) {
  const s = window.document.createElement("script");
  s.textContent = code;
  window.document.body.appendChild(s);
}
const ev = (expr) => { inject("window.__v = (" + expr + ")"); return window.__v; };
const $ = (id) => window.document.getElementById(id);

inject(`var floated = [], modeCalls = [], mode = "run", loads = [];
function togglePop(pop, anchor) { floated.push(pop.id); pop.hidden = !pop.hidden; }
function setMode(m) { modeCalls.push(m); mode = m; }`);
inject(fs.readFileSync(ROOT + "/js/features/drawer.js", "utf8"));
// the page's own handlers: each opener loads its data, then asks for the pane
inject(`
document.getElementById("btn-schedule").onclick = () => { loads.push("schedule"); togglePop(document.getElementById("schedule-pop"), document.getElementById("btn-schedule")); };
document.getElementById("btn-tests").onclick = () => { loads.push("tests"); togglePop(document.getElementById("tests-pop"), document.getElementById("btn-tests")); };
document.getElementById("btn-export").onclick = () => { loads.push("export"); };
`);

console.log("\n=== setup ===");
const tabs = [...window.document.querySelectorAll(".drawer-tabs button")];
check("every setting became a tab, in order", tabs.map(t => t.textContent),
  ["Schedule", "Triggers", "Approvals", "Tests", "Connectors", "Telegram", "Builder bot", "Messenger", "Models", "Org chart", "Team"]);
check("the old buttons are the tabs", tabs.slice(0, 5).map(t => t.id),
  ["btn-schedule", "btn-webhook", "btn-approvals", "btn-tests", "btn-connectors"]);
check("popovers became panes inside the drawer",
  [...window.document.querySelectorAll(".drawer-body > *")].map(p => p.id),
  ["schedule-pop", "webhook-pop", "approval-pop", "tests-pop", "connectors-pop", "telegram-pane", "builderbot-pane", "messenger-pane", "models-pane", "org-pane", "general-pane"]);
check("download and delete moved into the Team pane",
  [...$("general-pane").querySelectorAll("button")].map(b => b.id), ["btn-clone-team", "btn-share", "btn-export", "btn-del-team"]);
check("the drawer starts closed", $("drawer").classList.contains("open"), false);
check("the account menu was left alone", $("acct-menu").parentElement.tagName, "BODY");

console.log("\n=== opening ===");
$("btn-settings").click();
check("the gear opens the drawer on the first tab", [$("drawer").classList.contains("open"), $("drawer-title").textContent], [true, "Schedule"]);
check("opening runs that tab's own loader", ev("loads"), ["schedule"]);
check("the gear reports it is open", $("btn-settings").getAttribute("aria-expanded"), "true");
check("a pane does not float", ev("floated"), []);
$("btn-tests").click();
check("another tab switches the pane", [$("drawer-title").textContent, $("tests-pop").hidden, $("schedule-pop").hidden], ["Tests", false, true]);
check("only one pane shows at a time", [...window.document.querySelectorAll(".drawer-body > *")].filter(p => !p.hidden).map(p => p.id), ["tests-pop"]);
check("the selected tab is marked", tabs.map(t => t.getAttribute("aria-selected")), ["false", "false", "false", "true", "false", "false", "false", "false", "false", "false", "false"]);
tabs[10].click();
check("the Team tab shows its pane", [$("drawer-title").textContent, $("general-pane").hidden], ["Team", false]);
$("btn-schedule").click();
$("btn-settings").click();
check("the gear closes it again", $("drawer").classList.contains("open"), false);
$("btn-settings").click();
check("it reopens where it was", $("drawer-title").textContent, "Schedule");

console.log("\n=== closing ===");
$("drawer").dispatchEvent(new window.KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
check("Escape closes it", $("drawer").classList.contains("open"), false);
$("btn-settings").click();
$("drawer-close").click();
check("the close button closes it", $("drawer").classList.contains("open"), false);
check("the gear reports it is closed", $("btn-settings").getAttribute("aria-expanded"), "false");

console.log("\n=== other popovers and modes ===");
ev("togglePop(document.getElementById('acct-menu'), document.getElementById('btn-settings'))");
check("a normal popover still floats", ev("floated"), ["acct-menu"]);
$("btn-settings").click();
ev("setMode('build')");
check("leaving Run closes the drawer", $("drawer").classList.contains("open"), false);
check("the mode change still happens", [ev("modeCalls"), ev("mode")], [["build"], "build"]);
$("btn-settings").click();
ev("setMode('run')");
check("staying in Run keeps it open", $("drawer").classList.contains("open"), true);
const before = ev("modeCalls.length");
let transitions = 0;
window.document.startViewTransition = (fn) => { transitions++; fn(); return {}; };
window.matchMedia = () => ({ matches: false });
ev("setMode('dashboard')");
check("a mode change cross-fades when the browser can", [transitions, ev("modeCalls.length")], [1, before + 1]);
window.matchMedia = () => ({ matches: true });
ev("setMode('run')");
check("not when the person asked for less motion", [transitions, ev("mode")], [1, "run"]);

console.log(`\n${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
