import fs from "node:fs";
import { JSDOM } from "jsdom";

const ROOT = process.argv[2] || "frontend";
let pass = 0, fail = 0;
function check(what, got, want) {
  const ok = JSON.stringify(got) === JSON.stringify(want);
  if (ok) { pass++; console.log(`  [PASS] ${what}`); }
  else { fail++; console.log(`  [FAIL] ${what}\n         want ${JSON.stringify(want)}\n          got ${JSON.stringify(got)}`); }
}

const html = `<!doctype html><section id="right-pane"><div id="right-head">
<div id="viewseg"><button id="view-list" class="on" aria-selected="true"></button><button id="view-map" aria-selected="false"></button></div>
<button id="map-full" hidden></button></div>
<div id="crew"></div><div id="right"></div><div id="teammap" hidden></div></section>`;
const dom = new JSDOM(html, { url: "http://localhost", runScripts: "dangerously", pretendToBeVisual: true });
const { window } = dom;
const run = (src) => { const s = window.document.createElement("script"); s.textContent = src; window.document.body.appendChild(s); };
run(fs.readFileSync(`${ROOT}/js/core/dom.js`, "utf8"));
run(fs.readFileSync(`${ROOT}/js/features/figures.js`, "utf8"));
run(`var mode = "run", picked = null, pickedLog = []; function pickAgent(n) { picked = n; pickedLog.push(n); }`);
run(fs.readFileSync(`${ROOT}/js/features/teammap.js`, "utf8"));
const ev = (code) => window.eval(code);
const $ = (id) => window.document.getElementById(id);
Object.defineProperty($("teammap"), "clientWidth", { configurable: true, get: () => window.__w || 480 });

const spec = {
  main_agent: { name: "boss", goal: "Run the brief" },
  sub_agents: [
    { name: "lead", role: "Research lead", department: "Research", manages: ["reader", "checker"] },
    { name: "reader", role: "Reads sources", department: "Research" },
    { name: "checker", role: "Checks facts", department: "Research", active: false },
    { name: "writer", role: "Writes it up", department: "Editorial", nickname: "Wren" },
  ],
};

console.log("\n=== the shape ===");
const m = window.mapModel(spec);
check("every agent is a node, supervisor first", m.nodes.map(n => n.name), ["boss", "lead", "reader", "checker", "writer"]);
check("levels follow who manages whom", m.nodes.map(n => n.level), [0, 1, 2, 2, 1]);
check("arrows go from the one above", m.edges.map(e => e.from + ">" + e.to), ["boss>lead", "lead>reader", "lead>checker", "boss>writer"]);
check("leaders are marked", m.nodes.filter(n => n.lead).map(n => n.name), ["boss", "lead"]);
check("departments are listed once", m.depts, ["Research", "Editorial"]);
check("a switched-off agent is marked", m.nodes.find(n => n.name === "checker").off, true);
check("no team, no model", window.mapModel(null), null);
const loop = window.mapModel({ main_agent: { name: "b", goal: "" }, sub_agents: [
  { name: "x", manages: ["y"] }, { name: "y", manages: ["x"] }, { name: "z", manages: ["z", "ghost"] }] });
check("a management loop does not lose or repeat anyone", loop.nodes.map(n => n.name).sort(), ["b", "x", "y", "z"]);
check("a loop hangs from the supervisor", loop.nodes.filter(n => n.level === 1).length >= 1, true);

console.log("\n=== layout ===");
const wideLay = window.mapLayout(m, 900);
check("a tree is drawn when it fits", wideLay.wide, true);
check("the supervisor is centred over its reports", wideLay.pos.boss.x > wideLay.pos.lead.x - 1 && wideLay.pos.boss.y === 0, true);
check("children sit one level down", wideLay.pos.reader.y > wideLay.pos.lead.y && wideLay.pos.lead.y > wideLay.pos.boss.y, true);
check("no two cards on a level overlap", wideLay.pos.reader.x + wideLay.pos.reader.w <= wideLay.pos.checker.x, true);
check("every arrow has a path", wideLay.paths.every(p => p.d.startsWith("M")), true);
const listLay = window.mapLayout(m, 400);
check("a narrow pane gets an indented list", listLay.wide, false);
check("list rows go down in order", m.nodes.map(n => listLay.pos[n.name].y).every((y, i, a) => i === 0 || y > a[i - 1]), true);
check("deeper agents are indented", listLay.pos.reader.x > listLay.pos.lead.x && listLay.pos.lead.x > listLay.pos.boss.x, true);
check("a one-agent team is a list", window.mapLayout(window.mapModel({ main_agent: { name: "a", goal: "" }, sub_agents: [] }), 900).wide, false);

console.log("\n=== drawing ===");
window.renderMap(spec);
check("nothing is drawn until the map is open, but it is ready", $("teammap").querySelectorAll(".mnode").length, 5);
check("a card per agent", [...$("teammap").querySelectorAll(".mnode")].map(b => b.dataset.agent), ["boss", "lead", "reader", "checker", "writer"]);
check("a nickname is shown in place of the name", $("teammap").querySelector('[data-agent="writer"] .mname').textContent, "Wren");
check("an arrow per link", $("teammap").querySelectorAll(".medge").length, 4);
check("the departments get a legend", $("teammap").querySelectorAll(".mlegend span").length, 2);
check("a switched-off card says so", $("teammap").querySelector('[data-agent="checker"] .mword').textContent, "off");
window.__w = 900; window.renderMap();
check("a wide pane draws the tree", $("teammap").dataset.layout, "tree");
window.__w = 400; window.renderMap();
check("a narrow one draws the list", $("teammap").dataset.layout, "list");
window.renderMap(null);
check("no team says how to get one", $("teammap").textContent.includes("No team yet"), true);
window.renderMap({ main_agent: { name: 'a"b', goal: "<b>x</b>" }, sub_agents: [] });
check("names and roles are escaped", [$("teammap").innerHTML.includes("<b>x</b>"), $("teammap").querySelector(".mnode").dataset.agent], [false, 'a"b']);
window.renderMap(spec);

console.log("\n=== a run lights it up ===");
const card = (n) => $("teammap").querySelector(`[data-agent="${n}"]`);
const edge = (to) => $("teammap").querySelector(`.medge[data-to="${to}"]`);
window.mapEvent({ kind: "model_chosen", agent: "reader", text: "anthropic/claude-haiku-4-5 ($1 in / $5 out per million tokens) · cheapest" });
check("the chosen model shows as a short chip", [card("reader").querySelector(".mmodel").textContent, card("reader").querySelector(".mmodel").hidden], ["claude-haiku-4-5", false]);
window.mapEvent({ kind: "delegate", agent: "boss", to: "lead", text: "Find the Q3 numbers\nsecond line" });
check("the receiver is working", [card("lead").classList.contains("working"), card("lead").querySelector(".mword").textContent], [true, "working"]);
check("the sender is working too", card("boss").classList.contains("working"), true);
check("the arrow into the receiver is live", edge("lead").classList.contains("live"), true);
check("the receiver shows what it was asked", card("lead").querySelector(".mnote").textContent, "Find the Q3 numbers");
check("the sender shows who it handed to", card("boss").querySelector(".mnote").textContent, "→ lead");
window.mapEvent({ kind: "tool_call", agent: "reader", text: "web_search(q3)", tool: "web_search" });
window.mapEvent({ kind: "tool_call", agent: "reader", text: "web_search(q3 again)" });
check("tool calls are counted", card("reader").querySelector(".mcalls").textContent, "2 tools");
window.mapEvent({ kind: "agent_result", agent: "reader", text: "Found it." });
check("an answer finishes the agent", [card("reader").classList.contains("done"), edge("reader").classList.contains("ok")], [true, true]);
window.mapEvent({ kind: "error", agent: "writer", text: "no access" });
check("a failure is marked", [card("writer").classList.contains("failed"), edge("writer").classList.contains("bad")], [true, true]);
check("its card tells screen readers", card("writer").getAttribute("aria-label").includes("failed"), true);
window.mapEvent({ kind: "retry", agent: "lead", text: "retry 1 of 2: timeout" });
check("a retry shows as the agent's last words", card("lead").querySelector(".mnote").textContent, "retry 1 of 2: timeout");
window.mapEvent({ kind: "final", agent: "boss", text: "All done" });
check("the final answer finishes everything still working", ["boss", "lead"].map(n => card(n).classList.contains("done")), [true, true]);
check("a failed agent stays failed", card("writer").classList.contains("failed"), true);
check("a finished arrow stops flowing", edge("lead").classList.contains("live"), false);
window.mapEvent({ kind: "something_new", agent: "boss" });
check("an event it does not know changes nothing", card("boss").classList.contains("done"), true);
window.mapReset();
check("a new run starts clean", [...$("teammap").querySelectorAll(".mnode")].some(b => b.classList.contains("done") || b.classList.contains("failed")), false);
window.mapReplay([{ kind: "delegate", agent: "boss", to: "writer", text: "Draft" }, { kind: "agent_result", agent: "writer", text: "Drafted" }]);
check("an old run can be replayed", [card("writer").classList.contains("done"), card("writer").querySelector(".mnote").textContent], [true, "Drafted"]);
window.mapReset();
window.mapEvent({ kind: "thinking", agent: "boss" });
window.mapEvent({ kind: "cancelled", agent: "boss" });
check("cancelling stops what was working", card("boss").classList.contains("stopped"), true);

console.log("\n=== picking and switching ===");
card("lead").click();
check("clicking a card picks that agent and goes back to the steps", [ev("pickedLog"), $("view-list").getAttribute("aria-selected")], [["lead"], "true"]);
window.mapPaint();
check("the picked card is marked", card("lead").classList.contains("picked"), true);
$("view-map").click();
check("Map shows the map and hides the steps", [$("teammap").hidden, $("right-pane").classList.contains("mapview"), $("view-map").getAttribute("aria-selected")], [false, true, "true"]);
check("Expand is offered with the map", $("map-full").hidden, false);
$("map-full").click();
check("Expand fills the page", [$("teammap").classList.contains("full"), $("map-full").textContent], [true, "Close"]);
window.document.dispatchEvent(new window.KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
check("Escape closes it", $("teammap").classList.contains("full"), false);
$("map-full").click(); $("view-list").click();
check("List puts everything back and closes Expand", [$("teammap").hidden, $("right-pane").classList.contains("mapview"), $("teammap").classList.contains("full")], [true, false, false]);
$("view-map").click();
ev('mode = "dashboard"'); window.syncMapView();
check("the dashboard has no map", [$("viewseg").hidden, $("right-pane").classList.contains("mapview")], [true, false]);
ev('mode = "run"'); window.syncMapView();
check("a team on screen brings the switch back", $("viewseg").hidden, false);
$("view-map").click();
window.mapEvent({ kind: "delegate", agent: "lead", to: "reader", text: "go" });
check("a delegation sends a dot along its arrow", $("teammap").querySelectorAll(".mpacket").length, 1);

console.log(`\n${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
