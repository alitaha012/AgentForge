// Camera awareness C4: detector numbers to named cues, and the live cue panel.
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
const SRC = fs.readFileSync(`${ROOT}/js/features/cues.js`, "utf8");

function load(extra = "") {
  const ctx = { Math, Array, Object, Number, String, JSON, Date, console };
  vm.createContext(ctx);
  vm.runInContext(SRC + `\n;this.X = { CUES, CUE_NAMES, cuesPush, cuesReset, cuesSnapshot, cuesWindow, cuesHeadAngles, cuesSetBaseline, cuesOn, cuesTurns, cuesSwing };` + extra, ctx);
  return ctx.X;
}

// a rotation from yaw, pitch, roll in degrees: R = Ry * Rx * Rz, stored column by column
function matrix(yaw = 0, pitch = 0, roll = 0) {
  const d = Math.PI / 180, cy = Math.cos(yaw * d), sy = Math.sin(yaw * d), c = Math.cos(pitch * d), s = Math.sin(pitch * d), cr = Math.cos(roll * d), sr = Math.sin(roll * d);
  const r = [[cy * cr + sy * s * sr, -cy * sr + sy * s * cr, sy * c], [c * sr, c * cr, -s], [-sy * cr + cy * s * sr, sy * sr + cy * s * cr, cy * c]];
  const m = []; for (let col = 0; col < 4; col++) for (let row = 0; row < 4; row++) m.push(row < 3 && col < 3 ? r[row][col] : (row === col ? 1 : 0));
  return m;
}
function pose(o = {}) {
  const p = Array.from({ length: 33 }, () => [0.5, 0.5, 0, 0.99]);
  p[0] = [0.5, o.noseY ?? 0.3, 0, 0.99];
  const w = o.w ?? 0.2;
  p[11] = [0.5 - w / 2, 0.6, 0, o.shVis ?? 0.99]; p[12] = [0.5 + w / 2, 0.6, 0, o.shVis ?? 0.99];
  p[15] = o.lw || [0.3, 0.9, 0, o.wrVis ?? 0.99]; p[16] = o.rw || [0.7, 0.9, 0, o.wrVis ?? 0.99];
  return p;
}
// feed `sec` seconds of frames at 8 fps; fn(i, t) returns the frame's options
function feed(X, sec, fn, t0 = 0) {
  let snap = null; const n = Math.round(sec * 8);
  for (let i = 0; i < n; i++) {
    const t = t0 + i * 125, o = fn(i, t) || {};
    snap = X.cuesPush({
      type: "result", t, ms: 10, faces: o.noFace ? 0 : 1,
      face: o.noFace ? null : { blend: o.blend || {}, matrix: matrix(o.yaw || 0, o.pitch || 0, o.roll || 0) },
      pose: o.noPose ? null : pose(o.pose || {}),
    });
  }
  return snap;
}
const lvl = (s, n) => s.cues[n] && s.cues[n].level;
const val = (s, n) => s.cues[n] && s.cues[n].v;

console.log("\n-- the head angle from the matrix");
{
  const X = load();
  for (const [y, p, r] of [[0, 0, 0], [30, 0, 0], [0, -12, 0], [0, 0, 20], [30, -10, 15], [-25, 15, -10]]) {
    const a = X.cuesHeadAngles(matrix(y, p, r));
    check(`yaw ${y}, pitch ${p}, roll ${r} come back`, [a.yaw, a.pitch, a.roll].map(v => Math.round(v * 10) / 10), [y, p, r]);
  }
  const m = matrix(20, 5, 0).map((v, i) => (i % 5 === 0 || i < 12 ? v * 3 : v));
  const a = X.cuesHeadAngles(m);
  check("a scaled matrix gives the same angles", [Math.round(a.yaw), Math.round(a.pitch)], [20, 5]);
  check("no matrix, no angles", X.cuesHeadAngles(null), null);
}

console.log("\n-- face cues");
{
  const cases = [
    ["smile", { mouthSmileLeft: 0.6, mouthSmileRight: 0.6 }],
    ["frown", { mouthFrownLeft: 0.4, mouthFrownRight: 0.4 }],
    ["brow_furrow", { browDownLeft: 0.55, browDownRight: 0.55 }],
    ["brow_raise", { browInnerUp: 0.5 }],
    ["looking_away", { eyeLookOutLeft: 0.8, eyeLookInRight: 0.8 }],
    ["looking_down", { eyeLookDownLeft: 0.7, eyeLookDownRight: 0.7 }],
  ];
  for (const [name, blend] of cases) {
    const X = load();
    const s = feed(X, 3, () => ({ blend }));
    check(`${name}: shown clearly when the face does it`, lvl(s, name), "strong");
    check(`${name}: the other face cues stay quiet`, ["smile", "frown", "brow_furrow", "brow_raise", "looking_away", "looking_down"].filter(n => n !== name && lvl(s, n) !== "none"), []);
  }
  let X = load();
  let s = feed(X, 3, () => ({ blend: {} }));
  check("a neutral face reads as nothing", Object.entries(s.cues).filter(([n, c]) => c && c.level !== "none" && !["lean_in", "lean_back", "slump"].includes(n)).map(e => e[0]), []);
  X = load();
  s = feed(X, 3, (i) => ({ blend: i === 10 ? { mouthSmileLeft: 0.9, mouthSmileRight: 0.9 } : {} }));
  check("one noisy frame does not show", lvl(s, "smile"), "none");
  X = load();
  s = feed(X, 3, () => ({ yaw: 40 }));
  check("turning the head far to the side counts as looking away", lvl(s, "looking_away"), "strong");
  X = load();
  s = feed(X, 3, () => ({ roll: 25 }));
  check("a clear head tilt is shown", lvl(s, "head_tilt"), "strong");
  X = load();
  s = feed(X, 3, () => ({ roll: 3, yaw: 8 }));
  check("a small turn and tilt are not", [lvl(s, "head_tilt"), lvl(s, "looking_away")], ["none", "none"]);
  X = load(); X.cuesSetBaseline({ raw: { smile: 0.3 } });
  s = feed(X, 3, () => ({ blend: { mouthSmileLeft: 0.3, mouthSmileRight: 0.3 } }));
  check("the person's own neutral is subtracted (baseline)", lvl(s, "smile"), "none");
  s = feed(X, 3, () => ({ blend: { mouthSmileLeft: 0.8, mouthSmileRight: 0.8 } }), 5000);
  check("and a real smile still shows above it", lvl(s, "smile"), "strong");
}

console.log("\n-- eyes: heavy lids and blinking");
{
  let X = load();
  let s = feed(X, 6, (i) => ({ blend: { eyeBlinkLeft: i % 5 < 3 ? 0.8 : 0, eyeBlinkRight: i % 5 < 3 ? 0.8 : 0 } }));
  check("eyes closed most of the time read as heavy", lvl(s, "eyes_heavy"), "strong");
  X = load();
  s = feed(X, 30, (i) => ({ blend: { eyeBlinkLeft: i % 24 < 2 ? 0.8 : 0, eyeBlinkRight: i % 24 < 2 ? 0.8 : 0 } }));
  check("ordinary blinking is not heavy", lvl(s, "eyes_heavy"), "none");
  check("blinks are counted per minute (one every 3 s is about 20)", Math.round(s.blinkPerMin), 20);
  X = load();
  s = feed(X, 30, (i) => ({ blend: { eyeBlinkLeft: i < 4 ? 0.9 : 0.1, eyeBlinkRight: 0.1 } }));
  check("one eye closing (a wink) is not a blink", s.blinkPerMin, 0);
}

console.log("\n-- head gestures");
{
  const nod = (hz, amp) => (i, t) => ({ pitch: amp * Math.sin(2 * Math.PI * hz * t / 1000) });
  const shake = (hz, amp, extra = {}) => (i, t) => ({ yaw: amp * Math.sin(2 * Math.PI * hz * t / 1000), ...extra });
  let X = load();
  let s = feed(X, 2, nod(1.5, 10));
  check("nodding is a nod", lvl(s, "head_nod"), "strong");
  check("and not a shake", lvl(s, "head_shake"), "none");
  X = load();
  s = feed(X, 2, shake(1.5, 12));
  check("shaking the head is a shake", lvl(s, "head_shake"), "strong");
  check("and not a nod", lvl(s, "head_nod"), "none");
  check("a small shake is not looking away", lvl(s, "looking_away"), "none");
  X = load();
  s = feed(X, 2, shake(1.5, 12, { blend: { eyeLookOutLeft: 0.6, eyeLookInRight: 0.6 } }));
  check("head swings with the eyes sweeping along are looking around, not 'no'", lvl(s, "head_shake"), "none");
  X = load();
  s = feed(X, 2, (i, t) => ({ pitch: Math.min(15, t / 100) }));
  check("a slow drift of the head is not a nod", lvl(s, "head_nod"), "none");
  X = load();
  s = feed(X, 2, (i, t) => ({ pitch: t < 600 ? -t / 60 : -10 + (t - 600) / 60 }));
  check("one single dip is not yet a nod (it needs two swings)", lvl(s, "head_nod"), "none");
  X = load();
  s = feed(X, 2, nod(1.5, 0.6));
  check("tiny jitter is not a nod", lvl(s, "head_nod"), "none");
  X = load();
  feed(X, 2, nod(1.5, 10));
  s = feed(X, 1, () => ({}), 2000);
  const peak = 1;   // a full-strength nod
  check("a nod fades after it stops", val(s, "head_nod") < peak, true);
  s = feed(X, 3, () => ({}), 3000);
  check("and is gone a few seconds later", lvl(s, "head_nod"), "none");
}

console.log("\n-- body cues");
{
  const base = { raw: {}, shoulder: 0.2, neck: 1.5 };
  let X = load(); X.cuesSetBaseline(base);
  let s = feed(X, 3, () => ({ pose: { w: 0.3 } }));
  check("shoulders wider than the person's usual: leaning in", [lvl(s, "lean_in"), lvl(s, "lean_back")], ["strong", "none"]);
  X = load(); X.cuesSetBaseline(base);
  s = feed(X, 3, () => ({ pose: { w: 0.14 } }));
  check("shoulders narrower: leaning back", [lvl(s, "lean_back"), lvl(s, "lean_in")], ["strong", "none"]);
  X = load(); X.cuesSetBaseline(base);
  s = feed(X, 3, () => ({ pose: { noseY: 0.45 } }));
  check("head sinking toward the shoulders: slumped", lvl(s, "slump"), "strong");
  X = load(); X.cuesSetBaseline(base);
  s = feed(X, 3, () => ({}));
  check("the usual posture is none of them", [lvl(s, "lean_in"), lvl(s, "lean_back"), lvl(s, "slump")], ["none", "none", "none"]);
  X = load(); X.cuesSetBaseline(base);
  s = feed(X, 2, () => ({ pose: { lw: [0.52, 0.35, 0, 0.99] } }));
  check("a hand next to the face is noticed", lvl(s, "hand_to_face"), "strong");
  s = feed(X, 2, () => ({}), 2000);
  check("hands down: it fades within two seconds", lvl(s, "hand_to_face"), "none");
  X = load(); X.cuesSetBaseline(base);
  s = feed(X, 6, (i) => ({ pose: { lw: [i % 2 ? 0.25 : 0.35, 0.9, 0, 0.99], rw: [i % 2 ? 0.75 : 0.65, 0.9, 0, 0.99] } }));
  check("hands and body moving a lot read as fidgeting", lvl(s, "fidget"), "strong");
  X = load(); X.cuesSetBaseline(base);
  s = feed(X, 6, () => ({}));
  check("sitting still does not", lvl(s, "fidget"), "none");
  X = load(); X.cuesSetBaseline(base);
  s = feed(X, 3, () => ({ pose: { shVis: 0.2 } }));
  check("shoulders that cannot be seen give no lean, slump or fidget (unknown, not zero)", [s.cues.lean_in, s.cues.lean_back, s.cues.slump, s.cues.fidget], [null, null, null, null]);
  X = load(); X.cuesSetBaseline(base);
  s = feed(X, 3, () => ({ pose: { wrVis: 0.2 } }));
  check("wrists that cannot be seen give no hand cue", s.cues.hand_to_face, null);
  X = load(); X.cuesSetBaseline(base);
  s = feed(X, 3, () => ({ noPose: true }));
  check("no body in view: body cues unknown, face cues still work", [s.cues.slump, s.cues.fidget, s.cues.hand_to_face, s.present], [null, null, null, true]);
}

console.log("\n-- before the person's own baseline exists");
{
  const X = load();
  let s = feed(X, 4, () => ({}));
  check("for the first seconds the lean and slump cues are unknown", [s.cues.lean_in, s.cues.slump, s.provisional], [null, null, false]);
  s = feed(X, 10, () => ({}), 4000);
  check("then they compare with the last minute and say so", [lvl(s, "lean_in"), lvl(s, "slump"), s.provisional], ["none", "none", true]);
  s = feed(X, 6, () => ({ pose: { noseY: 0.5, w: 0.2 } }), 14000);
  check("a sudden slump against the last minute is seen", ["low", "medium", "strong"].includes(lvl(s, "slump")), true);
}

console.log("\n-- losing the face");
{
  const X = load();
  feed(X, 3, () => ({ blend: { mouthSmileLeft: 0.6, mouthSmileRight: 0.6 } }));
  let s = feed(X, 0.5, () => ({ noFace: true }), 3000);
  check("a half-second gap keeps the last reading", [s.present, lvl(s, "smile")], [true, "strong"]);
  s = feed(X, 2, () => ({ noFace: true }), 3500);
  check("after a second without a face: not present, face cues unknown", [s.present, s.cues.smile, s.cues.head_nod, s.cues.eyes_heavy], [false, null, null, null]);
  s = feed(X, 3, () => ({ blend: { mouthSmileLeft: 0.6, mouthSmileRight: 0.6 } }), 5500);
  check("when it comes back, it starts clean", [s.present, lvl(s, "smile")], [true, "strong"]);
}

console.log("\n-- windows for the fusion step");
{
  const X = load();
  feed(X, 4, () => ({ blend: { mouthSmileLeft: 0.6, mouthSmileRight: 0.6 } }));
  feed(X, 4, () => ({}), 4000);
  const w = X.cuesWindow(4000);
  check("the last four seconds: a smile that has faded", [w.smile.peak > 0.5, w.smile.mean < 0.5], [true, true]);
  const all = X.cuesWindow(8000);
  check("a longer window averages more", all.smile.mean > w.smile.mean, true);
  const n = load(); feed(n, 3, () => ({ noPose: true }));
  check("cues with no data are null", n.cuesWindow(3000).slump, null);
  const e = load();
  feed(e, 2, (i, t) => ({ pitch: 10 * Math.sin(2 * Math.PI * 1.5 * t / 1000) }));
  feed(e, 4, () => ({}), 2000);
  check("a nod stays visible in the window by its peak", e.cuesWindow(6000).head_nod.level, "strong");
  check("history is kept for twelve seconds only", (() => { feed(e, 20, () => ({}), 6000); return e.CUES.S.hist.length <= 12 * 8 + 1; })(), true);
}

console.log("\n-- the output is safe to hand on");
{
  const X = load();
  const s = feed(X, 3, () => ({ blend: { mouthSmileLeft: 0.6, mouthSmileRight: 0.6 } }));
  check("every cue name is present in a snapshot", Object.keys(s.cues), X.CUE_NAMES);
  check("a snapshot holds only numbers and words", JSON.stringify(s).includes("blend"), false);
  check("strengths are between 0 and 1", Object.values(s.cues).filter(Boolean).every(c => c.v >= 0 && c.v <= 1), true);
  let got = null; X.cuesOn((x) => { got = x; });
  X.cuesPush({ type: "result", t: 99999, ms: 1, faces: 0, face: null, pose: null });
  check("listeners are told about each reading", got && got.t, 99.999);
  X.cuesOn(() => { throw new Error("bad listener"); });
  let ok = true; try { X.cuesPush({ type: "result", t: 100125, ms: 1, faces: 0, face: null, pose: null }); } catch { ok = false; }
  check("a listener that fails does not stop the cues", ok, true);
  check("the cut-off numbers are used only for the live panel text, never sent anywhere", /fetch|XMLHttp|WebSocket|localStorage/.test(SRC), false);
}

console.log("\n-- following the detector");
{
  let cb = null;
  // the file registers its listener when detOn exists at load time
  const ctx2 = { Math, Array, Object, Number, String, JSON, Date, console, detOn: (f) => { cb = f; } };
  vm.createContext(ctx2);
  vm.runInContext(SRC + "\n;this.X = { CUES, cuesSnapshot, cuesPush };", ctx2);
  const r = { type: "result", t: 1000, ms: 5, faces: 1, face: { blend: { mouthSmileLeft: 0.6, mouthSmileRight: 0.6 }, matrix: matrix() }, pose: pose() };
  cb({ state: "loading", last: null });
  check("nothing happens before the detector is running", ctx2.X.cuesSnapshot(), null);
  cb({ state: "running", last: r });
  check("a running detector's result is read", ctx2.X.cuesSnapshot().t, 1);
  const t1 = ctx2.X.cuesSnapshot();
  cb({ state: "running", last: r });
  check("the same result is not read twice", ctx2.X.cuesSnapshot(), t1);
  cb({ state: "off", last: null });
  check("when detection stops, the readings are cleared", ctx2.X.cuesSnapshot(), null);
}

console.log("\n-- the live cue panel");
function boot() {
  const dom = new JSDOM(`<!doctype html><button id="rail-acct">a</button><div id="acct-menu"><button id="acct-add">add</button></div>`, { url: "http://localhost", runScripts: "dangerously", pretendToBeVisual: true });
  const { window } = dom;
  Object.defineProperty(window, "performance", { value: { now: () => 0 }, configurable: true });
  window.api = async (p) => ({ json: async () => ({ ready: true, models: {} }) });
  window.Worker = class { postMessage() {} terminate() {} };
  window.createImageBitmap = async () => ({ close() {} });
  window.navigator.mediaDevices = { getUserMedia: async () => { const t = { stop() {}, getSettings: () => ({}), addEventListener() {} }; return { getTracks: () => [t], getVideoTracks: () => [t] }; }, enumerateDevices: async () => [] };
  window.HTMLMediaElement.prototype.play = async function () {};
  for (const f of ["camera.js", "cuesdetect.js", "cues.js", "cuespanel.js"]) {
    const s = window.document.createElement("script"); s.textContent = fs.readFileSync(`${ROOT}/js/features/${f}`, "utf8"); window.document.body.appendChild(s);
  }
  const s = window.document.createElement("script");
  s.textContent = "window.CAM = CAM; window.CUEP = CUEP; window.cuesPush = cuesPush; window.camStop = camStop; window.CUES = CUES;";
  window.document.body.appendChild(s);
  return { window, doc: window.document };
}
const btn = (d, label) => [...d.querySelectorAll("button")].find(b => b.textContent === label);
{
  const b = boot();
  b.doc.getElementById("acct-camera").click(); btn(b.doc, "Turn on camera").click(); await tick(30);
  check("the cue panel is off by default", b.doc.querySelector(".cam-cues"), null);
  check("the pill offers it while the camera is on", !!btn(b.doc, "Show cues"), true);
  btn(b.doc, "Show cues").click();
  const panel = b.doc.querySelector(".cam-cues");
  check("it opens", !!panel, true);
  check("it has a row for every cue", panel.querySelectorAll(".cam-cue").length, 15);
  check("it is labelled for screen readers", [panel.getAttribute("role"), panel.getAttribute("aria-label")], ["group", "Live camera cues"]);
  check("it says it is a test view with rough numbers", panel.textContent.includes("first estimates"), true);
  check("before any reading it says it is looking", panel.querySelector(".cam-cues-head").textContent, "Looking for a face…");
  check("the button now says hide", !!btn(b.doc, "Hide cues"), true);
  const smile = { type: "result", t: 1000, ms: 1, faces: 1, face: { blend: { mouthSmileLeft: 0.6, mouthSmileRight: 0.6 }, matrix: matrix() }, pose: pose() };
  for (let i = 0; i < 24; i++) b.window.cuesPush({ ...smile, t: 1000 + i * 125 });
  const row = [...panel.querySelectorAll(".cam-cue")].find(r => r.textContent.startsWith("Smile"));
  check("a reading moves the bar and shows the word", [row.dataset.level, row.querySelector(".cam-cue-level").textContent], ["strong", "strong"]);
  check("the head line says a face was found", panel.querySelector(".cam-cues-head").textContent.startsWith("Face found"), true);
  check("cues with no data show a dash", [...panel.querySelectorAll(".cam-cue")].find(r => r.textContent.startsWith("Slumped")).querySelector(".cam-cue-level").textContent, "–");
  for (let i = 0; i < 20; i++) b.window.cuesPush({ type: "result", t: 5000 + i * 125, ms: 1, faces: 0, face: null, pose: null });
  check("losing the face is said plainly", panel.querySelector(".cam-cues-head").textContent, "No face in view");
  btn(b.doc, "Hide cues").click();
  check("hiding removes it", b.doc.querySelector(".cam-cues"), null);
  btn(b.doc, "Show cues").click();
  b.window.camStop();
  check("turning the camera off removes it too", [b.doc.querySelector(".cam-cues"), b.window.CUEP.el], [null, null]);
}
{
  const css = fs.readFileSync(`${ROOT}/styles/camera.css`, "utf8");
  check("the panel uses design tokens only (no hex colours)", /#[0-9a-fA-F]{3,6}\b/.test(css), false);
  check("the bar motion respects reduced motion", css.includes(".cam-cue-bar span { transition"), true);
  const html = fs.readFileSync(`${ROOT}/index.html`, "utf8");
  const at = (n) => html.indexOf(`features/${n}.js`);
  check("the page loads cues.js and cuespanel.js after the detector", at("cuesdetect") > 0 && at("cues") > at("cuesdetect") && at("cuespanel") > at("cues"), true);
}
console.log(`\n${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
