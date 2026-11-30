import fs from "node:fs";
import { JSDOM } from "jsdom";

const ROOT = process.argv[2] || "frontend";
let pass = 0, fail = 0;
function check(what, got, want) {
  const ok = JSON.stringify(got) === JSON.stringify(want);
  if (ok) { pass++; console.log(`  [PASS] ${what}`); }
  else { fail++; console.log(`  [FAIL] ${what}\n         want ${JSON.stringify(want)}\n          got ${JSON.stringify(got)}`); }
}

const html = `<!doctype html><button id="btn-connectors"></button>
<div id="connectors-pop" hidden><div id="cn-list"></div><span id="cn-note"></span>
<input id="cn-name"><input id="cn-url"><input id="cn-header"><input id="cn-secret" type="password"><input id="cn-dify" type="checkbox"><input id="cn-kb" type="checkbox"><input id="cn-dataset">
<button id="cn-add"></button><div id="cn-grants"></div></div>`;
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

let apiRes = {}, calls = [], posts = [], postRes = {};
window.api = async (path, opt = {}) => {
  calls.push({ path, method: opt.method || "GET", body: opt.body ? JSON.parse(opt.body) : undefined });
  if (apiRes instanceof Error) throw apiRes;
  return { json: async () => apiRes[path] ?? {} };
};
window.jpost = async (path, body) => { posts.push({ path, body }); if (postRes instanceof Error) throw postRes; return postRes; };
window.togglePop = () => {};
window.activeTeam = "t1";
inject(fs.readFileSync(ROOT + "/js/features/connectors.js", "utf8"));
const tick = () => new Promise(r => setTimeout(r, 10));

const server = { id: "s1", name: "docs <i>", url: "http://x", last_error: "", has_credential: true,
  tools: [{ key: "search", name: "search", description: "Look <b>up</b>", read_only: true, enabled: true, full_name: "mcp__docs__search" },
          { key: "wipe", name: "wipe", description: "", read_only: false, enabled: false, full_name: "mcp__docs__wipe" }] };
apiRes = {
  "/api/mcp/servers": { servers: [server] },
  "/api/mcp/teams/t1/grants": { available: ["mcp__docs__search"], agents: { finder: ["mcp__docs__search"], writer: [] } },
};

console.log("\n=== listing ===");
await ev("loadConnectors()");
await tick();
const list = window.$("cn-list");
check("the server and its tool counts are shown", list.textContent.includes("docs <i>") && list.textContent.includes(" · 2 tool(s), 1 on"), true);
check("a working server shows as connected", list.querySelector(".cn-status").dataset.state, "ok");
check("the status says so in words", list.querySelector(".cn-status").textContent, "Connected");
check("the link is drawn as connected", list.querySelector(".cn-link").dataset.state, "ok");
check("the Connectors button shows the summary", window.$("btn-connectors").dataset.state, "ok");
window.renderConnectors([{ ...server, last_error: "Could not reach the server" }]);
check("a failing server shows as not connected", list.querySelector(".cn-status").textContent, "Not connected");
check("the button turns to the failed state", window.$("btn-connectors").dataset.state, "bad");
ev("connectorBusy.add(\"s1\")");
window.renderConnectors([server]);
check("a server being checked shows as connecting", list.querySelector(".cn-status").dataset.state, "wait");
ev("connectorBusy.delete(\"s1\")");
window.renderConnectors([server]);
check("server names are text, not markup", list.querySelector("b i"), null);
check("tool descriptions are text, not markup", list.querySelector("label b"), null);
check("a tool that can change things is marked", list.textContent.includes("wipe (can change things)"), true);
check("only the enabled tool is ticked", [...list.querySelectorAll("input")].map(i => i.checked), [true, false]);
const grants = window.$("cn-grants");
check("each agent is listed", [...grants.querySelectorAll(".cn-agent")].map(r => r.dataset.agent), ["finder", "writer"]);
check("granted tools are ticked per agent",
  [...grants.querySelectorAll(".cn-agent")].map(r => [...r.querySelectorAll("input")].map(i => i.checked)), [[true], [false]]);

console.log("\n=== saving tool choices ===");
calls = [];
list.querySelectorAll("input")[1].checked = true;
await ev("saveConnectorTools('s1')");
check("the chosen tools are sent",
  calls.find(c => c.method === "PUT"), { path: "/api/mcp/servers/s1/tools", method: "PUT", body: { enabled: ["search", "wipe"] } });
check("it confirms", window.$("cn-note").textContent, "Saved. 2 tool(s) on.");

console.log("\n=== granting ===");
calls = [];
grants.querySelectorAll(".cn-agent")[1].querySelector("input").checked = true;
await ev("saveGrants()");
check("grants go to the team",
  calls.find(c => c.method === "PUT"), { path: "/api/mcp/teams/t1/grants", method: "PUT", body: { agents: { finder: ["mcp__docs__search"], writer: ["mcp__docs__search"] } } });

console.log("\n=== adding ===");
window.$("cn-name").value = " docs2 ";
window.$("cn-url").value = "https://e.com/mcp";
window.$("cn-header").value = "Authorization";
window.$("cn-secret").value = "Bearer abc";
postRes = { last_error: "", tools: [1, 2, 3] };
await ev("addConnector()");
check("the connector is posted",
  posts[0], { path: "/api/mcp/servers", body: { name: "docs2", url: "https://e.com/mcp", header_name: "Authorization", header_value: "Bearer abc" } });
check("the key field is cleared afterwards", [window.$("cn-secret").value, window.$("cn-url").value], ["", ""]);
check("the result is reported", window.$("cn-note").textContent, "Connected. 3 tool(s) found.");
window.$("cn-url").value = "x"; window.$("cn-secret").value = "";
postRes = { last_error: "The server refused the credentials (HTTP 401).", tools: [] };
await ev("addConnector()");
check("a key is not sent when none was typed", "header_value" in posts[1].body, false);
check("a refused connector says why", window.$("cn-note").textContent, "Saved, but: The server refused the credentials (HTTP 401).");
postRes = new Error("You already have a connector with that name. (400)");
await ev("addConnector()");
check("an error is shown", window.$("cn-note").textContent, "You already have a connector with that name. (400)");
window.$("cn-dify").checked = true;
window.$("cn-name").value = "faq"; window.$("cn-url").value = "http://localhost/v1"; window.$("cn-secret").value = "app-123";
postRes = { last_error: "", tools: [1] };
await ev("addConnector()");
check("a Dify app is posted as one", [posts[posts.length - 1].body.kind, posts[posts.length - 1].body.header_value], ["dify", "app-123"]);
check("the button is usable again", window.$("cn-add").disabled, false);
window.$("cn-dify").checked = false; window.$("cn-kb").checked = true;
window.$("cn-name").value = "docs"; window.$("cn-url").value = "http://localhost/v1"; window.$("cn-secret").value = "dataset-1";
window.$("cn-dataset").value = " 11111111-2222-3333-4444-555555555555 ";
postRes = { last_error: "", tools: [1] };
await ev("addConnector()");
check("a Dify knowledge base is posted with its id", [posts[posts.length - 1].body.kind, posts[posts.length - 1].body.dataset_id], ["dify_kb", "11111111-2222-3333-4444-555555555555"]);
check("the id field is cleared afterwards", window.$("cn-dataset").value, "");

console.log("\n=== removing and no team ===");
calls = [];
await ev("removeConnector('s1')");
check("remove calls DELETE", calls[0], { path: "/api/mcp/servers/s1", method: "DELETE", body: {} });
window.activeTeam = null;
await ev("loadGrants()");
check("without a team it says to open one", window.$("cn-grants").textContent.includes("Open a team"), true);
apiRes = { "/api/mcp/servers": { servers: [] } };
await ev("loadConnectors()");
check("an empty list says how to start", window.$("cn-list").textContent.includes("No connectors yet"), true);

console.log(`\n${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
