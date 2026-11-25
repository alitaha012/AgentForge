import fs from "node:fs";
import { JSDOM } from "jsdom";

const ROOT = process.argv[2] || "frontend";
let pass = 0, fail = 0;

function check(what, got, want) {
  const ok = JSON.stringify(got) === JSON.stringify(want);
  if (ok) { pass++; console.log(`  [PASS] ${what}`); }
  else { fail++; console.log(`  [FAIL] ${what}\n         want ${JSON.stringify(want)}\n          got ${JSON.stringify(got)}`); }
}

const html = `<!doctype html><div>
  <button id="btn-webhook">Webhook</button>
  <div id="webhook-pop" hidden>
    <span id="whk-status"></span>
    <div id="whk-reveal" hidden><textarea id="whk-url"></textarea></div>
    <textarea id="whk-message"></textarea><span id="whk-note"></span>
    <input id="dlv-url">
    <div id="dlv-reveal" hidden><textarea id="dlv-secret"></textarea></div>
    <span id="dlv-status"></span><span id="dlv-note"></span>
    <button id="dlv-save"></button><button id="dlv-test"></button><button id="dlv-rotate"></button>
  </div></div>`;

const dom = new JSDOM(html, { url: "http://localhost", runScripts: "dangerously" });
const { window } = dom;
function inject(code) {
  const el = window.document.createElement("script");
  el.textContent = code;
  window.document.body.appendChild(el);
}
function ev(expr) { inject("window.__v = (" + expr + ")"); return window.__v; }
window.$ = (id) => window.document.getElementById(id);

let apiCalls = [], apiResponse = {};
window.activeTeam = null;
window.api = async (path) => {
  apiCalls.push(path);
  if (apiResponse instanceof Error) throw apiResponse;
  const body = apiResponse[path] ?? {};
  return { json: async () => body };
};
let jpostCalls = [], jpostResponse = {};
window.jpost = async (path, body) => {
  jpostCalls.push({ path, body });
  if (jpostResponse instanceof Error) throw jpostResponse;
  return jpostResponse;
};
let jpatchCalls = [], jpatchResponse = {};
window.jpatch = async (path, body) => {
  jpatchCalls.push({ path, body });
  if (jpatchResponse instanceof Error) throw jpatchResponse;
  return jpatchResponse;
};
window.togglePop = () => {};

inject(fs.readFileSync(ROOT + "/js/features/teams.js", "utf8"));
async function tick() { await new Promise(r => setTimeout(r, 0)); }

console.log("\n=== rendering delivery status ===");
ev('fillDelivery({url:"https://h.example/x", configured:true, last:"delivered · HTTP 200 · now"})');
check("the URL fills the field", window.$("dlv-url").value, "https://h.example/x");
check("the last delivery is shown", window.$("dlv-status").textContent,
  "Last delivery: delivered · HTTP 200 · now");
ev('fillDelivery({url:"https://h.example/x", configured:true, last:""})');
check("configured with no delivery yet says it is on", window.$("dlv-status").textContent,
  "On — results are sent when a run ends");
ev("fillDelivery(null)");
check("unconfigured reads as off", window.$("dlv-status").textContent, "Off — no delivery URL");
check("unconfigured clears the field", window.$("dlv-url").value, "");

console.log("\n=== loading on open ===");
window.activeTeam = "t1";
apiResponse = { "/api/teams/t1/webhook": { enabled: false, configured: false, message: "" },
  "/api/teams/t1/webhook/delivery": { url: "https://a.example/", configured: true, last: "failed · HTTP 500 · x" } };
await ev("loadWebhookStatus()");
check("both the webhook and delivery status are fetched", apiCalls.slice(-2),
  ["/api/teams/t1/webhook", "/api/teams/t1/webhook/delivery"]);
check("delivery status renders", window.$("dlv-status").textContent, "Last delivery: failed · HTTP 500 · x");
window.activeTeam = null;
await ev("loadWebhookStatus()");
check("no active team resets delivery too", window.$("dlv-status").textContent, "Off — no delivery URL");

console.log("\n=== saving the URL ===");
window.activeTeam = "t1";
window.$("dlv-url").value = "  https://h.example/hook  ";
jpatchResponse = { url: "https://h.example/hook", configured: true, last: "", secret: "SECRET123" };
await ev("saveDelivery()");
await tick();
check("saves the trimmed URL to this team's delivery endpoint", jpatchCalls.at(-1),
  { path: "/api/teams/t1/webhook/delivery", body: { url: "https://h.example/hook" } });
check("a new secret is revealed once", [window.$("dlv-reveal").hidden, window.$("dlv-secret").value], [false, "SECRET123"]);
check("the note tells the user to copy it", window.$("dlv-note").textContent,
  "Saved. Copy the secret now — it won't be shown again.");
jpatchResponse = { url: "https://h.example/hook2", configured: true, last: "" };
await ev("saveDelivery()");
await tick();
check("saving without a new secret hides the reveal", window.$("dlv-reveal").hidden, true);
check("and says plain Saved", window.$("dlv-note").textContent, "Saved.");
window.$("dlv-url").value = "";
jpatchResponse = { url: "", configured: false, last: "" };
await ev("saveDelivery()");
await tick();
check("clearing the URL turns delivery off", window.$("dlv-note").textContent, "Delivery turned off.");
jpatchResponse = new Error("Can't deliver there: private (400)");
await ev("saveDelivery()");
await tick();
check("a rejected URL shows the reason", window.$("dlv-note").textContent, "Can't deliver there: private (400)");
check("the button is re-enabled", window.$("dlv-save").disabled, false);
window.activeTeam = null;
jpatchCalls = [];
await ev("saveDelivery()");
check("saving with no active team does nothing", jpatchCalls.length, 0);

console.log("\n=== test send and rotate ===");
window.activeTeam = "t1";
jpostCalls = [];
jpostResponse = { ok: true, detail: "HTTP 200" };
await ev("testDelivery()");
await tick();
check("test posts to the test endpoint", jpostCalls.map(c => c.path), ["/api/teams/t1/webhook/delivery/test"]);
check("success is reported", window.$("dlv-note").textContent, "Test delivered (HTTP 200).");
jpostResponse = { ok: false, detail: "HTTP 404" };
await ev("testDelivery()");
await tick();
check("failure is reported with the reason", window.$("dlv-note").textContent, "Test failed: HTTP 404");
jpostResponse = new Error("Set a delivery URL first. (400)");
await ev("testDelivery()");
await tick();
check("an API error is shown", window.$("dlv-note").textContent, "Set a delivery URL first. (400)");
jpostResponse = { secret: "NEWSECRET" };
await ev("rotateDeliverySecret()");
await tick();
check("rotate posts to the rotate endpoint", jpostCalls.at(-1).path, "/api/teams/t1/webhook/delivery/rotate");
check("the new secret is revealed", [window.$("dlv-reveal").hidden, window.$("dlv-secret").value], [false, "NEWSECRET"]);
window.activeTeam = null;
jpostCalls = [];
await ev("testDelivery()");
await ev("rotateDeliverySecret()");
check("both do nothing with no active team", jpostCalls.length, 0);

console.log(`\n${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
