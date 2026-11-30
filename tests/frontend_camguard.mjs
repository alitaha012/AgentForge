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

function make() {
  const ctx = { Math, Array, Object, Number, String, JSON, Set, Date, console, Promise, setTimeout, setInterval, clearInterval };
  ctx.CAM = { state: "off", listeners: [], video: null };
  ctx.camOn = (fn) => ctx.CAM.listeners.push(fn);
  ctx.DET = { state: "running", targetFps: 8 };
  vm.createContext(ctx);
  vm.runInContext(read("features/camguard.js") + "\n;this.G = { GUARD, guardLuma, guardStep, guardMute, guardBattery, guardUsable, guardShort, guardNote };", ctx);
  return ctx;
}
const px = (r, g, b, n = 4) => { const a = []; for (let i = 0; i < n; i++) a.push(r, g, b, 255); return a; };

console.log("\n-- brightness");
let c = make(), G = c.G;
check("black is 0", G.guardLuma(px(0, 0, 0)), 0);
check("white is 1", Math.round(G.guardLuma(px(255, 255, 255)) * 1000) / 1000, 1);
check("an empty frame is unknown", G.guardLuma([]), null);

console.log("\n-- too dark needs three dark readings, light needs two");
G.guardStep(0.05); G.guardStep(0.05);
check("two dark readings are not enough", G.GUARD.dark, false);
G.guardStep(0.05);
check("three dark readings pause the camera hints", G.GUARD.dark, true);
check("usable is false", G.guardUsable(), false);
check("the short status says so", G.guardShort(), "paused: too dark");
check("the note tells what to do", G.guardNote().includes("Turn on a light"), true);
G.guardStep(0.12);
check("a reading between the limits changes nothing", G.GUARD.dark, true);
G.guardStep(0.3);
check("one bright reading is not enough", G.GUARD.dark, true);
G.guardStep(0.3);
check("two bright readings bring it back", G.GUARD.dark, false);
check("usable again", G.guardUsable(), true);
check("no note when fine", G.guardNote(), "");

console.log("\n-- a flicker does not switch it");
c = make(); G = c.G;
G.guardStep(0.05); G.guardStep(0.05); G.guardStep(0.3); G.guardStep(0.05); G.guardStep(0.05);
check("dark, bright, dark, dark stays on", G.GUARD.dark, false);

console.log("\n-- a blocked or covered camera");
c = make(); G = c.G;
let seen = 0; vm.runInContext("GUARD.listeners.push(() => { this.__n = (this.__n||0) + 1; })", c);
G.guardMute(true);
check("muted pauses hints", G.guardUsable(), false);
check("short status", G.guardShort(), "paused: camera blocked");
check("note names it", G.guardNote().includes("blocked or covered"), true);
G.guardMute(true);
check("repeating it does not notify again", c.__n, 1);
G.guardMute(false);
check("unmute resumes", G.guardUsable(), true);
check("listeners were told twice", c.__n, 2);

console.log("\n-- low battery halves the detection rate");
c = make(); G = c.G;
G.guardBattery(0.15, false);
check("low and unplugged: 4 fps", c.DET.targetFps, 4);
G.guardBattery(0.15, true);
check("charging: back to 8 fps", c.DET.targetFps, 8);
G.guardBattery(0.5, false);
check("plenty of charge: stays 8", c.DET.targetFps, 8);
G.guardBattery(0.19, false);
check("just under 20 percent: 4 fps", c.DET.targetFps, 4);

console.log("\n-- the camera turning off clears the pause");
c = make(); G = c.G;
G.guardMute(true);
for (const f of c.CAM.listeners) f("off");
check("off resets the pause", G.GUARD.muted, false);

console.log("\n-- awareness drops the camera part but keeps the voice");
{
  const sent = [];
  const x = { Math, Array, Object, Number, String, JSON, Set, Date, console, Promise, setTimeout, setInterval, clearInterval, FormData, Response,
    API: "", showGate() {}, fetch: async (url, o) => { sent.push({ url, o }); return new Response(JSON.stringify(x.reply || {}), { status: 200 }); } };
  x.CAM = { state: "on", listeners: [] }; x.camOn = (fn) => x.CAM.listeners.push(fn);
  x.DET = { state: "running", targetFps: 8 };
  x.CUES = { baseline: { raw: {} } };
  x.cuesWindow = () => ({ smile: { level: "strong" } });
  x.cuesCount = () => ({ frames: 40, face: 40 });
  vm.createContext(x);
  vm.runInContext(read("core/api.js") + "\n" + read("features/fusion.js") + "\n" + read("features/camguard.js") + "\n" + read("features/awareness.js") +
    "\n;this.X = { api, GUARD, guardStep };", x);
  const f = () => { const d = new FormData(); d.append("audio", "x"); return d; };
  const turn = async () => {
    x.reply = { text: "hello", prosody: { compared: true, cues: { pace: { dir: "faster", level: "strong" } } } };
    await x.X.api("/api/voice", { method: "POST", body: f() });
    await tick();
    await x.X.api("/api/chat", { method: "POST", body: JSON.stringify({ session_id: "s", message: "hi" }) });
    return JSON.parse(sent[sent.length - 1].o.body);
  };
  let b = await turn();
  check("in good light the camera part is sent", (b.awareness.camera || []).map(i => i.key), ["smile"]);
  x.X.guardStep(0.02); x.X.guardStep(0.02); x.X.guardStep(0.02);
  b = await turn();
  check("in the dark no camera part is sent", (b.awareness.camera || []).length, 0);
  check("the voice part still is", (b.awareness.voice || []).map(i => i.key), ["pace"]);
}

console.log(`\n${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
