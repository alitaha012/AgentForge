import fs from "node:fs";
import { JSDOM } from "jsdom";

const ROOT = process.argv[2] || "frontend";
let pass = 0, fail = 0;
function check(what, got, want) {
  const ok = JSON.stringify(got) === JSON.stringify(want);
  if (ok) { pass++; console.log(`  [PASS] ${what}`); }
  else { fail++; console.log(`  [FAIL] ${what}\n         want ${JSON.stringify(want)}\n          got ${JSON.stringify(got)}`); }
}

const html = `<!doctype html><button id="btn-knowledge"></button>
<div id="knowledge-pop" hidden><div id="kb-list"></div><span id="kb-count"></span>
<input id="kb-file" type="file" multiple><input id="kb-title"><textarea id="kb-text"></textarea>
<button id="kb-add-text"></button><input id="kb-url"><button id="kb-add-url"></button>
<span id="kb-note"></span><div id="kb-agents"></div><input id="kb-q"><button id="kb-search"></button>
<div id="kb-results"></div></div>`;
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

const view = (over = {}) => ({
  docs: [{ id: "d1", title: "Refund <b>policy</b>", kind: "md", chunks: 3, bytes: 2048, warnings: [] },
         { id: "d2", title: "FAQ", kind: "web", chunks: 1, bytes: 300,
           warnings: [{ line: 4, why: "tells the AI to ignore its instructions" }] }],
  totals: { docs: 2, chunks: 4 }, limits: { docs: 50, passages: 3000, file_mb: 5 },
  types: [".pdf", ".md"], agents: { reader: false, writer: false }, fulltext: true, ...over,
});
let calls = [], res = {}, fail_with = null;
window.api = async (path, opt = {}) => {
  calls.push({ path, method: opt.method || "GET", body: opt.body instanceof window.FormData ? "FORM" : (opt.body ? JSON.parse(opt.body) : undefined) });
  if (fail_with) throw fail_with;
  const key = (opt.method || "GET") + " " + path.split("?")[0];
  return { json: async () => res[key] ?? view() };
};
window.togglePop = () => { window.__popped = true; };
window.activeTeam = "t1";
inject(fs.readFileSync(ROOT + "/js/features/knowledge.js", "utf8"));
const tick = () => new Promise(r => setTimeout(r, 10));

console.log("\n=== listing ===");
await ev("loadKnowledge()");
const list = window.$("kb-list");
check("each document is shown with its passages and size",
  [...list.querySelectorAll(".kb-meta")].map(e => e.textContent), ["md · 3 passages · 2 KB", "web · 1 passage · 300 B"]);
check("titles are text, not markup", [list.querySelector(".kb-title b"), list.querySelector(".kb-title").textContent], [null, "Refund <b>policy</b>"]);
check("a document that reads like instructions is flagged, with the reason",
  [list.querySelectorAll(".kb-warn").length, list.querySelector(".kb-warn").title], [1, "line 4: tells the AI to ignore its instructions"]);
check("the totals and limits are shown", window.$("kb-count").textContent, "2 of 50 documents · 4 passages");
check("the file picker only offers supported types", window.$("kb-file").accept, ".pdf,.md");
check("agents are listed unticked, with a hint that none can search yet",
  [[...window.$("kb-agents").querySelectorAll("input")].map(i => i.checked), window.$("kb-agents").textContent.includes("No agent can search")], [[false, false], true]);

console.log("\n=== adding ===");
calls = [];
window.$("kb-text").value = "  The warranty lasts two years.  ";
window.$("kb-title").value = "Warranty";
res["POST /api/teams/t1/knowledge/text"] = { ...view(), title: "Warranty", replaced: false };
await ev("addKnowledgeText()");
check("pasted text is sent with its title", calls[0], { path: "/api/teams/t1/knowledge/text", method: "POST", body: { title: "Warranty", text: "The warranty lasts two years." } });
check("the boxes empty and the result is said", [window.$("kb-text").value, window.$("kb-note").textContent], ["", 'Added "Warranty".']);
window.$("kb-text").value = "  ";
calls = [];
await ev("addKnowledgeText()");
check("empty text sends nothing and says what to do", [calls.length, window.$("kb-note").textContent], [0, "Paste some text first."]);
calls = [];
window.$("kb-url").value = "https://example.com/faq";
res["POST /api/teams/t1/knowledge/url"] = { ...view(), title: "FAQ", replaced: true };
await ev("addKnowledgeUrl()");
check("a page address is sent", calls[0], { path: "/api/teams/t1/knowledge/url", method: "POST", body: { url: "https://example.com/faq" } });
check("an updated page says updated", window.$("kb-note").textContent, 'Updated "FAQ".');
fail_with = new Error("That page could not be reached. (400)");
window.$("kb-url").value = "https://nope.invalid";
await ev("addKnowledgeUrl()");
check("a failure is shown and the address kept", [window.$("kb-note").textContent, window.$("kb-url").value], ["That page could not be reached. (400)", "https://nope.invalid"]);
check("the buttons come back after a failure", window.$("kb-add-url").disabled, false);
fail_with = null;

console.log("\n=== uploading ===");
calls = [];
const file = new window.File(["hello"], "handbook.md", { type: "text/markdown" });
Object.defineProperty(window.$("kb-file"), "files", { value: [file], configurable: true });
res["POST /api/teams/t1/knowledge/upload"] = { ...view(), results: [{ ok: true, title: "handbook.md" }, { ok: false, title: "bad.exe", error: "not supported" }] };
await ev("uploadKnowledge()");
check("files go up as a form", calls[0], { path: "/api/teams/t1/knowledge/upload", method: "POST", body: "FORM" });
check("successes and refusals are both reported", window.$("kb-note").textContent, "Added 1 document. bad.exe: not supported");

console.log("\n=== removing and access ===");
calls = [];
res["DELETE /api/teams/t1/knowledge/d1"] = view({ docs: [] , totals: { docs: 0, chunks: 0 } });
list.querySelector(".kb-doc button").click();
await tick();
check("remove deletes that document", calls[0], { path: "/api/teams/t1/knowledge/d1", method: "DELETE", body: {} });
check("the list updates", window.$("kb-list").textContent.includes("No documents yet"), true);
await ev("renderKnowledge(" + JSON.stringify(view({ agents: { reader: true, writer: false } })) + ")");
check("agents who can search are ticked and the hint goes",
  [[...window.$("kb-agents").querySelectorAll("input")].map(i => i.checked), window.$("kb-agents").textContent.includes("No agent can search")], [[true, false], false]);
calls = [];
window.$("kb-agents").querySelectorAll("input")[1].checked = true;
res["PUT /api/teams/t1/knowledge/grants"] = view({ agents: { reader: true, writer: true } });
window.$("kb-grants-save").click();
await tick();
check("the ticks are saved by agent name", calls[0], { path: "/api/teams/t1/knowledge/grants", method: "PUT", body: { agents: { reader: true, writer: true } } });

console.log("\n=== trying a search ===");
calls = [];
window.$("kb-q").value = "refund days";
res["GET /api/teams/t1/knowledge/search"] = { results: [{ title: "Policy", section: "Refunds", text: "Within <i>30</i> days." }] };
await ev("searchKnowledge()");
check("the query is encoded and sent", calls[0].path, "/api/teams/t1/knowledge/search?q=refund%20days");
check("a passage shows its source and is text", [window.$("kb-results").querySelector("b").textContent, window.$("kb-results").querySelector("i"), window.$("kb-results").textContent.includes("Within <i>30</i> days.")], ["Policy · Refunds", null, true]);
res["GET /api/teams/t1/knowledge/search"] = { results: [] };
await ev("searchKnowledge()");
check("no match is said plainly", window.$("kb-results").textContent, "Nothing matches. Try other keywords.");

console.log("\n=== no team ===");
window.activeTeam = "";
await ev("loadKnowledge()");
check("without a team the controls are off and say why",
  [window.$("kb-add-text").disabled, window.$("kb-file").disabled, window.$("kb-list").textContent], [true, true, "Open a team to give it documents."]);
window.activeTeam = "t1";
ev("openKnowledgePop()");
check("the pane opens through the shared opener", window.__popped, true);

console.log(`\n${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
