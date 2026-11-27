import fs from "node:fs";
import { JSDOM } from "jsdom";

const ROOT = process.argv[2] || "frontend";
let pass = 0, fail = 0;
function check(what, got, want) {
  const ok = JSON.stringify(got) === JSON.stringify(want);
  if (ok) { pass++; console.log(`  [PASS] ${what}`); }
  else { fail++; console.log(`  [FAIL] ${what}\n         want ${JSON.stringify(want)}\n          got ${JSON.stringify(got)}`); }
}

const dom = new JSDOM(`<!doctype html><aside id="drawer"></aside><button id="tab-builderbot"></button><div id="chat"></div>`,
  { url: "http://localhost", runScripts: "dangerously" });
const { window } = dom;
const $ = id => window.document.getElementById(id);
function inject(code) {
  const s = window.document.createElement("script");
  s.textContent = code; window.document.body.appendChild(s);
}
const ev = expr => { inject("window.__v = (" + expr + ")"); return window.__v; };
const tick = ms => new Promise(r => setTimeout(r, ms));

inject(`var calls = [], reply = {}, opened = 0, settingsTab = 0, synced = 0;
const $ = id => document.getElementById(id);
async function api(path, opts) { calls.push([path, (opts||{}).method||"GET"]);
  const r = typeof reply[path] === "function" ? reply[path]() : reply[path];
  if (r instanceof Error) throw r;
  return { json: async () => r }; }
function toggleDrawer() { opened++; $("drawer").classList.add("open"); }
function syncTelegram() { synced++; }
$("tab-builderbot").onclick = () => { settingsTab++; };`);
// poll faster than production so the test is quick
inject(fs.readFileSync(ROOT + "/js/features/teambot.js", "utf8").replace("const TEAMBOT_POLL_MS = 3000;", "const TEAMBOT_POLL_MS = 20;"));

const card = () => { const c = window.document.createElement("div"); window.document.body.appendChild(c); window.__card = c; return c; };
const text = c => c.querySelector(".tb-text").textContent;
const labels = c => [...c.querySelectorAll(".tb-actions > *")].map(e => e.textContent);
const START = "/api/teams/t1/telegram/create-bot";

console.log("\n=== the offer after a team is built ===");
ev("offerTeamBot('t1', 'Acme Ops')");
let c = window.document.querySelector("#chat .teambot");
check("a card is added to the chat", !!c, true);
check("it asks about a bot for this team", text(c).includes("Telegram bot just for Acme Ops"), true);
check("with a yes and a no", labels(c), ["Create Telegram bot", "Not now"]);
c.querySelectorAll("button")[1].click();
check("not now leaves it alone", [text(c).includes("Settings > Telegram"), ev("calls.length")], [true, 0]);

console.log("\n=== each answer the server can give ===");
const run = async (answer) => { const k = card(); ev(`reply[${JSON.stringify(START)}] = ${JSON.stringify(answer)}`); await ev("teamBotStart('t1', window.__card)"); return k; };
c = await run({ state: "no-bot" });
check("no builder bot: says to connect one", [text(c).includes("builder bot"), labels(c)], [true, ["Open Builder bot settings", "Try again"]]);
c.querySelector("button").click();
check("and the button opens that settings tab", [ev("opened"), ev("settingsTab")], [1, 1]);
c = await run({ state: "no-chat", bot: "my_builder_bot" });
check("no linked chat: explains why it matters", [text(c).includes("@my_builder_bot"), text(c).includes("confirmed")], [true, true]);
c = await run({ state: "needs-mode", bot: "my_builder_bot" });
check("needs Bot Management Mode: says so", [text(c).includes("Bot Management Mode"), labels(c)], [true, ["Try again"]]);
c = await run({ state: "already", bot: "acme_bot" });
check("already has a bot: shows it", [text(c), c.querySelector("a").href], ["This team already has a Telegram bot: @acme_bot.", "https://t.me/acme_bot"]);
c = await run({ state: "ready", url: "https://evil.example/x" });
check("a link that is not Telegram's is never shown", c.querySelector("a"), null);
c = await run({ state: "ready", bot: "b", url: "https://t.me/newbot/b/acme_1a2b_bot?name=Acme+Ops" });
const a = c.querySelector("a");
check("a Telegram link opens safely in a new tab", [a.href, a.target, a.rel], ["https://t.me/newbot/b/acme_1a2b_bot?name=Acme+Ops", "_blank", "noopener"]);
check("it says to confirm in Telegram", text(c).includes("press Create"), true);

console.log("\n=== waiting for the confirmation ===");
ev(`reply["/api/teams/t1/telegram"] = { configured: false }`);
await tick(80);
check("it keeps waiting while nothing is configured", text(c).includes("press Create"), true);
ev(`reply["/api/teams/t1/telegram"] = { configured: true, bot: "acme_ops_bot" }`);
await tick(120);
check("when the bot appears the card says so", text(c), "Ready: @acme_ops_bot is this team's bot, and your chat is linked to it. Open it and send a task.");
check("and links to it", c.querySelector("a").href, "https://t.me/acme_ops_bot");
check("and the Telegram tab refreshes", ev("synced") >= 1, true);
const n = ev("calls.length");
await tick(100);
check("polling stops once it is done", ev("calls.length"), n);

console.log("\n=== errors and removed cards ===");
c = card(); ev(`reply[${JSON.stringify(START)}] = new Error("Server down (503)")`);
await ev("teamBotStart('t1', window.__card)");
check("a server error is shown with a retry", [text(c), labels(c)], ["Server down (503)", ["Try again"]]);
c = await run({ state: "ready", bot: "b", url: "https://t.me/newbot/b/x_bot" });
ev(`reply["/api/teams/t1/telegram"] = { configured: false }`);
c.remove();
const m = ev("calls.length");
await tick(100);
check("polling stops when the card is gone", ev("calls.length") - m <= 1, true);

console.log(`\n${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
