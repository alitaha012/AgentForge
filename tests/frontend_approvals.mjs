import fs from "node:fs";
import { JSDOM } from "jsdom";

const ROOT = process.argv[2] || "frontend";
let pass = 0, fail = 0;
function check(what, got, want) {
  const ok = JSON.stringify(got) === JSON.stringify(want);
  if (ok) { pass++; console.log(`  [PASS] ${what}`); }
  else { fail++; console.log(`  [FAIL] ${what}\n         want ${JSON.stringify(want)}\n          got ${JSON.stringify(got)}`); }
}

const html = `<!doctype html><div id="chat"></div>
  <button id="btn-approvals"></button>
  <div id="approval-pop" hidden><div id="apr-list"></div>
  <span id="apr-status"></span><span id="apr-note"></span><button id="apr-save"></button></div>`;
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
window.api = async (path) => { apiCalls.push(path); return { json: async () => apiRes[path] ?? {} }; };
let posts = [], postRes = { status: "approved" };
window.jpost = async (path, body) => { posts.push({ path, body }); if (postRes instanceof Error) throw postRes; return postRes; };
let patches = [], patchRes = { agents: [] };
window.jpatch = async (path, body) => { patches.push({ path, body }); if (patchRes instanceof Error) throw patchRes; return patchRes; };
let pops = 0;
window.togglePop = () => { pops++; };
window.activeTeam = "t1";
inject("var runSpec = {sub_agents:[{name:'mailer'},{name:'reader'}]};");
inject(fs.readFileSync(ROOT + "/js/features/teams.js", "utf8"));
const tick = () => new Promise(r => setTimeout(r, 0));

console.log("\n=== settings popover ===");
ev('fillApprovals({agents:["mailer"]})');
const boxes = [...window.document.querySelectorAll("#apr-list input")];
check("one checkbox per agent", boxes.map(b => b.value), ["mailer", "reader"]);
check("gated agents are ticked", boxes.map(b => b.checked), [true, false]);
inject("window.activeTeam = 't1'");
apiRes = { "/api/teams/t1/approvals": { agents: ["reader"] },
           "/api/approvals/pending": { approvals: [{ id: "p1", agent: "mailer", instruction: "send it" }] } };
await ev("loadApprovals()");
check("the saved setting is loaded", [...window.document.querySelectorAll("#apr-list input")].map(b => b.checked), [false, true]);
check("a pending request is shown as a card", window.document.querySelectorAll(".approval").length, 1);
await ev("loadApprovals()");
check("reopening does not duplicate the card", window.document.querySelectorAll(".approval").length, 1);
window.document.querySelectorAll("#apr-list input")[0].checked = true;
patchRes = { agents: ["mailer", "reader"] };
await ev("saveApprovals()");
await tick();
check("save sends the ticked agents", patches.at(-1), { path: "/api/teams/t1/approvals", body: { agents: ["mailer", "reader"] } });
check("the note says how many", window.$("apr-note").textContent, "Saved. 2 agent(s) need your OK.");
patchRes = new Error("Unknown agent: ghost (400)");
await ev("saveApprovals()");
await tick();
check("an error is shown", window.$("apr-note").textContent, "Unknown agent: ghost (400)");
check("the button is re-enabled", window.$("apr-save").disabled, false);

console.log("\n=== approval card ===");
ev('showApproval({approval_id:"a<1>", agent:"mailer", text:"<b>send</b>"})');
const card = [...window.document.querySelectorAll(".approval")].find(c => c.dataset.id === "a<1>");
check("the card names the agent", card.querySelector(".deliv-head").textContent, "mailer is waiting for your OK");
check("the instruction is editable text, not markup", card.querySelector("textarea").value, "<b>send</b>");
check("no markup was injected", card.querySelector("b"), null);
card.querySelector("textarea").value = "send it gently";
card.querySelector("input").value = "  fine  ";
postRes = { status: "approved" };
card.querySelector("button.row").click();
await tick();
check("approve posts the edit and reason", posts.at(-1), { path: "/api/approvals/a<1>/decide", body: { approve: true, note: "fine", instruction: "send it gently" } });
check("the card confirms and locks", [card.querySelector("[role=status]").textContent, card.querySelector("textarea").disabled], ["Approved.", true]);

ev('showApproval({approval_id:"b2", agent:"mailer", text:"x"})');
const c2 = [...window.document.querySelectorAll(".approval")].find(c => c.dataset.id === "b2");
postRes = { status: "rejected" };
c2.querySelector("button.danger").click();
await tick();
check("reject posts approve:false", posts.at(-1).body.approve, false);
postRes = new Error("That request was already answered (409)");
ev('showApproval({approval_id:"c3", agent:"mailer", text:"x"})');
const c3 = [...window.document.querySelectorAll(".approval")].find(c => c.dataset.id === "c3");
c3.querySelector("button.row").click();
await tick();
check("a refused decision shows why and can be retried", [c3.querySelector("[role=status]").textContent, c3.querySelector("button").disabled],
  ["That request was already answered (409)", false]);
ev('closeApproval({approval_id:"c3", status:"expired", text:"approval expired"})');
check("a card closed by the server locks and says so", [c3.querySelector("button").disabled, c3.querySelector("[role=status]").textContent.startsWith("That request")], [true, true]);
ev('showApproval({approval_id:"d4", agent:"x", text:"y"})');
ev('closeApproval({approval_id:"d4", status:"expired", text:"e"})');
const c4 = [...window.document.querySelectorAll(".approval")].find(c => c.dataset.id === "d4");
check("an expired card says the agent was skipped", c4.querySelector("[role=status]").textContent, "Expired — the agent was skipped.");
ev('showApproval({agent:"x", text:"y"})');
check("an event without an id is ignored", window.document.querySelectorAll(".approval").length, 5);
window.activeTeam = null;
pops = 0;
ev("openApprovalPop()");
check("opening with no active team does nothing", pops, 0);

console.log(`\n${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
