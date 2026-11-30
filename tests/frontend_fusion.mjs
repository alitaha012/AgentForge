// Camera awareness C7: camera cues and voice numbers become one hedged line.
import fs from "node:fs";
import vm from "node:vm";
import { JSDOM } from "jsdom";
const ROOT = process.argv[2] || "frontend";
let pass = 0, fail = 0;
function check(what, got, want) {
  const ok = JSON.stringify(got) === JSON.stringify(want);
  if (ok) { pass++; console.log(`  [PASS] ${what}`); }
  else { fail++; console.log(`  [FAIL] ${what}\n         want ${JSON.stringify(want)}\n          got ${JSON.stringify(got)}`); }
}
const tick = (ms = 15) => new Promise(r => setTimeout(r, ms));
const read = (f) => fs.readFileSync(`${ROOT}/js/features/${f}`, "utf8");

function pure() {
  const ctx = { Math, Array, Object, Number, String, JSON, Set, console };
  vm.createContext(ctx);
  vm.runInContext(read("fusion.js") + "\n;this.X = { fuse, fuseNow, FUSE_MAX_CHARS, FUSE_MIN_FRAMES };", ctx);
  return ctx.X;
}
const X = pure();
const F = { frames: 40, face: 40 };
const cue = (level) => ({ mean: 0.8, peak: 0.9, level });
const voice = (k, dir, level) => ({ compared: true, cues: { level_db: null, pace: null, pause_share: null, pitch_spread_st: null, [k]: { dir, level } } });
const go = (o) => X.fuse({ frames: F, calibrated: true, ...o });

console.log("\n-- nothing to say");
{
  check("no data gives no line", go({ win: null, prosody: null }).line, "");
  const r = go({ win: { smile: cue("none"), frown: cue("low") }, prosody: null });
  check("weak readings are dropped and the turn is empty", [r.empty, r.line], [true, ""]);
  check("cues that were not seen (null) are ignored", go({ win: { smile: null }, prosody: null }).empty, true);
}

console.log("\n-- the line");
{
  const r = go({ win: { brow_furrow: cue("strong"), looking_down: cue("medium"), lean_back: cue("low") }, prosody: null });
  check("strong first, then medium, weak left out", r.items.map(i => i.key), ["brow_furrow", "looking_down"]);
  check("the line says what was seen and how strongly", r.line.startsWith("Observed while speaking (a hint from the camera): eyebrows drawn together (strong), looking down (medium)."), true);
  check("it always says to ask and not to assume", r.line.endsWith("Low confidence; ask, do not assume."), true);
  const words = /\b(sad|angry|anger|stress|stressed|tired|confused|happy|upset|frustrat|anxious|bored|lying|honest|depress)/i;
  const all = [go({ win: Object.fromEntries(Object.keys({ smile: 1, frown: 1, brow_furrow: 1, brow_raise: 1, eyes_heavy: 1, looking_away: 1, looking_down: 1, head_tilt: 1, head_nod: 1, lean_in: 1, slump: 1, hand_to_face: 1, fidget: 1 }).map(k => [k, cue("strong")])), prosody: null }).line];
  check("it never names a feeling or a state of mind", words.test(all[0]), false);
}

console.log("\n-- without a calibration");
{
  const cold = (win) => X.fuse({ win, frames: F, prosody: null, calibrated: false });
  check("a medium face cue is not trusted against an average face", cold({ brow_furrow: cue("medium") }).empty, true);
  check("a strong one is", cold({ brow_furrow: cue("strong") }).items.length, 1);
  check("looking down is not trusted before calibration", cold({ looking_down: cue("strong") }).empty, true);
  check("posture is held to the same rule", cold({ slump: cue("medium") }).empty, true);
  check("gestures and eyes do not depend on a baseline, so medium counts", cold({ head_nod: cue("medium"), eyes_heavy: cue("medium"), fidget: cue("medium"), hand_to_face: cue("medium") }).items.length, 4);
  check("with a calibration a medium face cue counts", go({ win: { brow_furrow: cue("medium") }, prosody: null }).items.length, 1);
}

console.log("\n-- not enough camera readings");
{
  const few = X.fuse({ win: { head_nod: cue("strong") }, frames: { frames: 30, face: X.FUSE_MIN_FRAMES - 1 }, prosody: null, calibrated: true });
  check("too few readings with a face give no camera part", few.empty, true);
  const v = X.fuse({ win: { head_nod: cue("strong") }, frames: { frames: 30, face: 2 }, prosody: voice("pace", "faster", "strong"), calibrated: true });
  check("the voice part still counts", [v.items.map(i => i.key), v.line.includes("from the voice")], [["pace"], true]);
  check("no frames info at all is treated as no camera", X.fuse({ win: { head_nod: cue("strong") }, frames: null, prosody: null, calibrated: true }).empty, true);
}

console.log("\n-- the voice");
{
  check("a voice not yet compared (too few turns) says nothing", go({ win: null, prosody: { compared: false, cues: {} } }).empty, true);
  check("a low voice difference is dropped", go({ win: null, prosody: voice("pace", "faster", "low") }).empty, true);
  const r = go({ win: null, prosody: voice("pause_share", "more pauses", "medium") });
  check("a medium one is kept in plain words", r.items[0].text, "pausing more than usual");
  check("with only the voice the line says so and has low confidence", [r.line.includes("a hint from the voice"), r.confidence], [true, "low"]);
  const both = go({ win: { head_shake: cue("medium") }, prosody: voice("level_db", "quieter", "strong") });
  check("camera and voice together: some confidence, both named", [both.confidence, both.line.includes("the camera and the voice"), both.line.includes("Some confidence")], ["some", true, true]);
  check("the stronger item comes first", both.items.map(i => i.key), ["level_db", "head_shake"]);
  const tie = go({ win: { head_nod: cue("medium") }, prosody: voice("pace", "slower", "medium") });
  check("at the same strength the camera comes first", tie.items.map(i => i.src), ["camera", "voice"]);
}

console.log("\n-- contradictions");
{
  const r = go({ win: { smile: cue("strong"), frown: cue("strong"), eyes_heavy: cue("medium") }, prosody: null });
  check("smile and a turned-down mouth are reported as mixed, not averaged", [r.items.map(i => i.key), r.mixed], [["eyes_heavy"], ["smiling and mouth turned down"]]);
  check("the line says so", r.line.includes("mixed signals: smiling and mouth turned down"), true);
  const m = go({ win: { head_nod: cue("strong"), head_shake: cue("strong") }, prosody: null });
  check("a nod and a shake together are mixed", [m.empty, m.mixed], [false, ["nodding and shaking the head"]]);
  check("a line made only of a mix still hedges", m.line.includes("ask, do not assume"), true);
  const l = go({ win: { lean_in: cue("strong"), lean_back: cue("strong") }, prosody: null });
  check("leaning in and back are mixed", l.mixed, ["leaning in and leaning back"]);
}

console.log("\n-- limits");
{
  const win = { smile: cue("strong"), brow_furrow: cue("strong"), looking_away: cue("strong"), eyes_heavy: cue("strong"), head_tilt: cue("medium"), fidget: cue("medium") };
  const r = go({ win, prosody: voice("pace", "faster", "strong") });
  check("at most four items", r.items.length, 4);
  check("the strong ones win the places", r.items.every(i => i.level === "strong"), true);
  check("the line stays within its length limit", r.line.length <= X.FUSE_MAX_CHARS, true);
  const long = go({ win: Object.fromEntries(["smile", "brow_furrow", "looking_away", "eyes_heavy"].map(k => [k, cue("strong")])), prosody: voice("pitch_spread_st", "livelier", "strong") });
  check("a long line is shortened from the end", [long.line.length <= X.FUSE_MAX_CHARS, long.line.endsWith("ask, do not assume.")], [true, true]);
}

console.log("\n-- from the live cues");
{
  const ctx = { Math, Array, Object, Number, String, JSON, Date, Set, console };
  vm.createContext(ctx);
  vm.runInContext(read("cues.js") + "\n" + read("fusion.js") + "\n;this.X = { cuesPush, cuesCount, fuseNow, cuesSetBaseline, CUES };", ctx);
  const Y = ctx.X;
  const m = () => { const a = []; for (let c = 0; c < 4; c++) for (let r = 0; r < 4; r++) a.push(r === c ? 1 : 0); return a; };
  const pose = Array.from({ length: 33 }, () => [0.5, 0.5, 0, 0.99]); pose[0] = [0.5, 0.3, 0, 0.99]; pose[11] = [0.4, 0.6, 0, 0.99]; pose[12] = [0.6, 0.6, 0, 0.99];
  check("no readings: nothing to say", [Y.fuseNow(null).empty, Y.cuesCount(6000)], [true, { frames: 0, face: 0 }]);
  for (let i = 0; i < 40; i++) Y.cuesPush({ t: i * 125, faces: 1, face: { blend: { browDownLeft: 0.95, browDownRight: 0.95 }, matrix: m() }, pose });
  check("readings are counted", Y.cuesCount(6000), { frames: 40, face: 40 });
  const cold = Y.fuseNow(null);
  check("a strong furrowed brow is enough even before calibration", cold.line.includes("eyebrows drawn together (strong)"), true);
  Y.cuesSetBaseline({ raw: { brow_furrow: 0.9 } });
  for (let i = 0; i < 70; i++) Y.cuesPush({ t: 5000 + i * 125, faces: 1, face: { blend: { browDownLeft: 0.95, browDownRight: 0.95 }, matrix: m() }, pose });
  check("after a calibration at rest like that it reads as nothing", Y.fuseNow(null).items.filter(i => i.key === "brow_furrow").length, 0);
  check("a window of 1 second holds fewer readings", Y.cuesCount(1000).frames < 40, true);
}

console.log("\n-- the test panel");
{
  const dom = new JSDOM(`<!doctype html><button id="rail-acct">a</button><div id="acct-menu"><button id="acct-add">add</button></div>`, { url: "http://localhost", runScripts: "dangerously", pretendToBeVisual: true });
  const { window } = dom;
  Object.defineProperty(window, "performance", { value: { now: () => 0 }, configurable: true });
  window.api = async () => ({ json: async () => ({ ready: true, models: {} }) });
  window.Worker = class { postMessage() {} terminate() {} };
  window.createImageBitmap = async () => ({ close() {} });
  window.navigator.mediaDevices = { getUserMedia: async () => { const t = { stop() {}, getSettings: () => ({}), addEventListener() {} }; return { getTracks: () => [t], getVideoTracks: () => [t] }; }, enumerateDevices: async () => [] };
  window.HTMLMediaElement.prototype.play = async function () {};
  for (const f of ["camera.js", "cuesdetect.js", "cues.js", "cuescalib.js", "fusion.js", "cuespanel.js"]) { const s = window.document.createElement("script"); s.textContent = read(f); window.document.body.appendChild(s); }
  const s = window.document.createElement("script"); s.textContent = "window.cuesPush = cuesPush;"; window.document.body.appendChild(s);
  const d = window.document;
  d.getElementById("acct-camera").click(); [...d.querySelectorAll("button")].find(b => b.textContent === "Turn on camera").click(); await tick(30);
  [...d.querySelectorAll("button")].find(b => b.textContent === "Show cues").click();
  const el = d.querySelector(".cam-fuse");
  check("the panel has a line for what the agent would be told", !!el, true);
  const mtx = (() => { const a = []; for (let c = 0; c < 4; c++) for (let r = 0; r < 4; r++) a.push(r === c ? 1 : 0); return a; })();
  const pose = Array.from({ length: 33 }, () => [0.5, 0.5, 0, 0.99]); pose[0] = [0.5, 0.3, 0, 0.99]; pose[11] = [0.4, 0.6, 0, 0.99]; pose[12] = [0.6, 0.6, 0, 0.99];
  window.cuesPush({ t: 0, faces: 1, face: { blend: {}, matrix: mtx }, pose });
  check("with nothing to say it says so", el.textContent, "Would tell the agent: nothing worth saying.");
  for (let i = 1; i < 60; i++) window.cuesPush({ t: i * 125, faces: 1, face: { blend: { browDownLeft: 0.95, browDownRight: 0.95 }, matrix: mtx }, pose });
  check("with a strong cue it shows the line", el.textContent.startsWith("Would tell the agent: Observed while speaking") && el.textContent.includes("eyebrows drawn together (strong)"), true);
  const before = el.textContent;
  for (let i = 0; i < 4; i++) window.cuesPush({ t: 7500 + i * 100, faces: 1, face: { blend: {}, matrix: mtx }, pose });
  check("it is refreshed about once a second, not on every frame", el.textContent, before);
}

console.log("\n-- the page");
{
  const html = fs.readFileSync(`${ROOT}/index.html`, "utf8");
  const at = (n) => html.indexOf(`features/${n}.js`);
  check("fusion.js loads after cues.js and before cuespanel.js", at("fusion") > at("cues") && at("fusion") < at("cuespanel"), true);
  const css = fs.readFileSync(`${ROOT}/styles/camera.css`, "utf8");
  check("the new styles use tokens only", /#[0-9a-fA-F]{3,6}\b/.test(css), false);
  const src = read("fusion.js");
  check("fusion touches no page, network or storage", /\b(document|fetch|localStorage|sessionStorage|XMLHttpRequest|WebSocket)\b/.test(src.replace(/\/\/.*$/gm, "")), false);
}
console.log(`\n${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
