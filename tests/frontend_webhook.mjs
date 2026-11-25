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
  <button id="btn-webhook">Webhook</button>
  <div class="pop" id="webhook-pop" hidden>
    <span id="whk-status"></span>
    <div id="whk-reveal" hidden>
      <textarea id="whk-url" readonly></textarea>
      <button id="whk-copy">Copy command</button>
    </div>
    <textarea id="whk-message"></textarea>
    <span id="whk-note"></span>
    <button id="whk-save-msg">Save message</button>
    <button id="whk-rotate">Generate new URL</button>
    <button id="whk-disable">Disable</button>
    <input id="dlv-url"><div id="dlv-reveal" hidden><textarea id="dlv-secret"></textarea></div>
    <span id="dlv-status"></span><span id="dlv-note"></span>
  </div>
</div>`;

const dom = new JSDOM(html, { url: "http://localhost", runScripts: "dangerously" });
const { window } = dom;

function inject(code) {
  const el = window.document.createElement("script");
  el.textContent = code;
  window.document.body.appendChild(el);
}
function ev(expr) {
  inject("window.__v = (" + expr + ")");
  return window.__v;
}

window.$ = (id) => window.document.getElementById(id);

let apiCalls = [];
let apiResponse = { enabled: false, configured: false, message: "" };
window.activeTeam = null;
window.api = async (path) => {
  apiCalls.push(path);
  if (apiResponse instanceof Error) throw apiResponse;
  const body = apiResponse;
  return { json: async () => body };
};

let jpostCalls = [];
let jpostResponse = { ok: true };
window.jpost = async (path, body) => {
  jpostCalls.push({ path, body });
  if (jpostResponse instanceof Error) throw jpostResponse;
  return jpostResponse;
};

let jpatchCalls = [];
let jpatchResponse = { ok: true };
window.jpatch = async (path, body) => {
  jpatchCalls.push({ path, body });
  if (jpatchResponse instanceof Error) throw jpatchResponse;
  return jpatchResponse;
};

let togglePopCalls = [];
window.togglePop = (...args) => { togglePopCalls.push(args); };

inject(fs.readFileSync(ROOT + "/js/features/teams.js", "utf8"));

const { fillWebhookStatus, loadWebhookStatus, openWebhookPop, rotateWebhook,
       copyWebhookCommand, saveWebhookMessage, disableWebhook } = window;

async function tick() { await new Promise(res => setTimeout(res, 0)); }


console.log("\n=== rendering a fetched webhook status ===");

{
  ev('fillWebhookStatus({enabled: true, configured: true, message: "ping"})');
  check("an enabled webhook says so",
    window.$("whk-status").textContent, "On — calls to its URL will run this team");
  check("the saved message fills the field",
    window.$("whk-message").value, "ping");
  check("the one-time reveal panel stays collapsed on a routine status load",
    window.$("whk-reveal").hidden, true);
}

{
  ev('fillWebhookStatus({enabled: false, configured: true, message: ""})');
  check("configured but disabled reads as such, not as 'never generated'",
    window.$("whk-status").textContent, "Off (a URL exists but is disabled)");
}

{
  ev("fillWebhookStatus(null)");
  check("never configured at all reads as its own distinct state",
    window.$("whk-status").textContent, "Off — no URL generated yet");
  check("a null status clears any old message", window.$("whk-message").value, "");
}


console.log("\n=== loading status on open ===");

{
  window.activeTeam = null;
  togglePopCalls = [];
  ev("openWebhookPop()");
  check("opening with no active team does nothing",
    togglePopCalls.length, 0);
}

{
  window.activeTeam = "t1";
  apiCalls = [];
  apiResponse = { enabled: true, configured: true, message: "m" };
  togglePopCalls = [];
  await ev("openWebhookPop()");
  await tick();
  check("opening with an active team fetches that team's own status (and its delivery status)",
    apiCalls, ["/api/teams/t1/webhook", "/api/teams/t1/webhook/delivery"]);
  check("...and toggles the popover open",
    togglePopCalls.length, 1);
}

{
  window.activeTeam = "t1";
  apiResponse = new Error("Team not found (404)");
  await ev("loadWebhookStatus()");
  check("a failed status fetch falls back to the 'never generated' state, not a crash",
    window.$("whk-status").textContent, "Off — no URL generated yet");
}


console.log("\n=== generating / rotating a token ===");

{
  window.activeTeam = "t1";
  jpostCalls = [];
  jpostResponse = { token: "s3cr3t-token-value-000000000000", enabled: true };
  await ev("rotateWebhook()");
  await tick();
  check("rotating posts to this team's own rotate endpoint",
    jpostCalls.map(c => c.path), ["/api/teams/t1/webhook/rotate"]);
  check("the reveal panel is shown with a ready-to-run command",
    window.$("whk-url").value,
    'curl -X POST "http://localhost/api/teams/t1/webhook/trigger" '
    + '-H "Authorization: Bearer s3cr3t-token-value-000000000000"');
  check("the reveal panel is no longer hidden",
    window.$("whk-reveal").hidden, false);
  check("status flips to enabled immediately, without waiting for a reload",
    window.$("whk-status").textContent, "On — calls to its URL will run this team");
  check("the note warns this is the only time the token is shown",
    window.$("whk-note").textContent,
    "Copy this now — the token is shown only this once.");
  check("the button is re-enabled afterwards",
    window.$("whk-rotate").disabled, false);
}

{
  window.activeTeam = "t1";
  jpostResponse = Object.assign(new Error("Team not found (404)"), {});
  await ev("rotateWebhook()");
  await tick();
  check("a failed rotate shows the error instead of a silent failure",
    window.$("whk-note").textContent, "Team not found (404)");
}

{
  window.activeTeam = null;
  jpostCalls = [];
  await ev("rotateWebhook()");
  check("rotating with no active team does nothing",
    jpostCalls.length, 0);
}


console.log("\n=== copying the generated command ===");

{
  let copied = null;
  window.navigator.clipboard = { writeText: async (text) => { copied = text; } };
  window.$("whk-url").value = "curl ... token-abc";
  await ev("copyWebhookCommand()");
  await tick();
  check("the clipboard API is used when available",
    copied, "curl ... token-abc");
  check("a confirmation note is shown",
    window.$("whk-note").textContent, "Copied.");
}

{
  delete window.navigator.clipboard;
  let selected = false;
  window.$("whk-url").select = () => { selected = true; };
  await ev("copyWebhookCommand()");
  await tick();
  check("without a clipboard API, the field is selected for manual copy",
    selected, true);
  check("the note explains what to do instead",
    window.$("whk-note").textContent, "Select-all and copy manually.");
}


console.log("\n=== saving the message override ===");

{
  window.activeTeam = "t1";
  jpatchCalls = [];
  jpatchResponse = { message: "new message" };
  window.$("whk-message").value = "  new message  ";
  await ev("saveWebhookMessage()");
  await tick();
  check("saving PATCHes this team's own webhook endpoint",
    jpatchCalls.map(c => c.path), ["/api/teams/t1/webhook"]);
  check("...with the trimmed message",
    jpatchCalls[0].body, { message: "new message" });
  check("a confirmation note is shown",
    window.$("whk-note").textContent, "Saved.");
}

{
  window.activeTeam = "t1";
  jpatchResponse = Object.assign(new Error("Team not found (404)"), {});
  await ev("saveWebhookMessage()");
  await tick();
  check("a failed save shows the error instead of a silent failure",
    window.$("whk-note").textContent, "Team not found (404)");
}

{
  window.activeTeam = null;
  jpatchCalls = [];
  await ev("saveWebhookMessage()");
  check("saving with no active team does nothing",
    jpatchCalls.length, 0);
}


console.log("\n=== disabling ===");

{
  window.activeTeam = "t1";
  jpostCalls = [];
  jpostResponse = { enabled: false };
  window.$("whk-reveal").hidden = false;
  await ev("disableWebhook()");
  await tick();
  check("disabling posts to this team's own disable endpoint",
    jpostCalls.map(c => c.path), ["/api/teams/t1/webhook/disable"]);
  check("status reflects disabled-but-configured, not 'never generated'",
    window.$("whk-status").textContent, "Off (a URL exists but is disabled)");
  check("any revealed token is hidden again",
    window.$("whk-reveal").hidden, true);
  check("a confirmation note is shown",
    window.$("whk-note").textContent, "Disabled.");
}

{
  window.activeTeam = "t1";
  jpostResponse = Object.assign(new Error("Team not found (404)"), {});
  await ev("disableWebhook()");
  await tick();
  check("a failed disable shows the error instead of a silent failure",
    window.$("whk-note").textContent, "Team not found (404)");
}

{
  window.activeTeam = null;
  jpostCalls = [];
  await ev("disableWebhook()");
  check("disabling with no active team does nothing",
    jpostCalls.length, 0);
}


console.log(`\n${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
