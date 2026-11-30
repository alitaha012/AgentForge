// Camera awareness C8: the request hooks that carry cues from a spoken message to the chat.
import fs from "node:fs";
import vm from "node:vm";
const ROOT = process.argv[2] || "frontend";
let pass = 0, fail = 0;
function check(what, got, want) {
  const ok = JSON.stringify(got) === JSON.stringify(want);
  if (ok) { pass++; console.log(`  [PASS] ${what}`); }
  else { fail++; console.log(`  [FAIL] ${what}\n         want ${JSON.stringify(want)}\n          got ${JSON.stringify(got)}`); }
}
const tick = (ms = 15) => new Promise(r => setTimeout(r, ms));
const read = (f) => fs.readFileSync(`${ROOT}/js/${f}`, "utf8");

function make({ camera = true, detector = true, calibrated = true } = {}) {
  const sent = [];
  const ctx = { Math, Array, Object, Number, String, JSON, Set, Date, console, Promise, setTimeout, FormData, Response,
    API: "", showGate() {}, fetch: async (url, o) => { sent.push({ url, o }); return new Response(JSON.stringify(ctx.reply || {}), { status: 200 }); } };
  ctx.CAM = { state: camera ? "on" : "off", listeners: [] };
  ctx.camOn = (fn) => ctx.CAM.listeners.push(fn);
  ctx.DET = { state: detector ? "running" : "off" };
  ctx.CUES = { baseline: calibrated ? { raw: {} } : null };
  ctx.cuesWindow = () => ({ smile: { level: "strong" }, brow_furrow: { level: "low" } });
  ctx.cuesCount = () => ({ frames: 40, face: 40 });
  vm.createContext(ctx);
  vm.runInContext(read("core/api.js") + "\n" + read("features/fusion.js") + "\n" + read("features/awareness.js") +
    "\n;this.X = { api, API_HOOKS, AWARE };", ctx);
  ctx.sent = sent;
  return ctx;
}
const form = () => { const f = new FormData(); f.append("audio", "x"); return f; };
const speak = async (c, reply = { text: "hello", prosody: { compared: true, cues: { pace: { dir: "faster", level: "strong" } } } }) => {
  c.reply = reply;
  await c.X.api("/api/voice", { method: "POST", body: form() });
  await tick();
};
const chat = async (c) => {
  await c.X.api("/api/chat", { method: "POST", body: JSON.stringify({ session_id: "s", message: "hi" }) });
  return JSON.parse(c.sent[c.sent.length - 1].o.body);
};

console.log("\n-- a spoken turn carries the cues once");
{
  const c = make();
  await speak(c);
  check("the voice upload asks for the voice numbers", c.sent[0].o.body.get("prosody"), "1");
  const b = await chat(c);
  check("the chat gets camera and voice items", [b.awareness.camera, b.awareness.voice],
    [[{ key: "smile", level: "strong" }], [{ key: "pace", dir: "faster", level: "strong" }]]);
  check("the message itself is unchanged", [b.message, b.session_id], ["hi", "s"]);
  const b2 = await chat(c);
  check("it is used once: the next message carries nothing", b2.awareness, undefined);
}

console.log("\n-- team runs and the badge");
{
  const c = make();
  const made = [];
  c.document = { querySelectorAll: () => [{ querySelector: () => null, appendChild: (n) => made.push(n) }] };
  c.document.createElement = () => ({});
  vm.runInContext("document = this.document", c);
  await speak(c);
  await c.X.api("/api/teams/t1/run", { method: "POST", body: JSON.stringify({ message: "go" }) });
  const body = JSON.parse(c.sent[c.sent.length - 1].o.body);
  check("a team run carries the cues too", [body.message, !!body.awareness], ["go", true]);
  check("a badge is added to the person's message", [made.length, made[0].className, made[0].textContent], [1, "aware-badge", "camera and voice hints sent"]);
  const d = make();
  await speak(d);
  await d.X.api("/api/teams/t1/tests/run", { method: "POST", body: JSON.stringify({}) });
  check("other team calls carry nothing", JSON.parse(d.sent[d.sent.length - 1].o.body).awareness, undefined);
}

console.log("\n-- nothing is sent when there is nothing to send");
{
  const c = make({ camera: false });
  await speak(c);
  check("camera off: no prosody flag", c.sent[0].o.body.get("prosody"), null);
  check("camera off: chat has no awareness", (await chat(c)).awareness, undefined);
  const d = make({ detector: false });
  await speak(d);
  check("detector not running: nothing carried", (await chat(d)).awareness, undefined);
  const e = make();
  await e.X.api("/api/chat", { method: "POST", body: JSON.stringify({ message: "typed" }) });
  check("a typed message carries nothing", JSON.parse(e.sent[0].o.body).awareness, undefined);
  const f = make();
  await speak(f, { text: "" });
  check("nothing heard: nothing carried", (await chat(f)).awareness, undefined);
}

console.log("\n-- timing and safety");
{
  const c = make();
  await speak(c);
  c.X.AWARE.turn.at -= 200000;
  check("an old turn expires", (await chat(c)).awareness, undefined);
  const d = make();
  d.reply = { text: "hello" };
  await d.X.api("/api/voice", { method: "POST", body: form() });
  const mid = await chat(d);   // answer not read yet
  check("a chat sent before the voice answer is read carries nothing", mid.awareness, undefined);
  const e = make();
  await speak(e);
  e.CAM.state = "off";
  check("camera stopped before sending: nothing carried", (await chat(e)).awareness, undefined);
  const g = make();
  g.X.API_HOOKS.before.unshift(() => { throw new Error("boom"); });
  g.reply = {};
  const r = await g.X.api("/api/ping");
  check("a hook that throws does not break a request", r.status, 200);
}

console.log(`\n${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
