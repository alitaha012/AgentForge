// Camera awareness C5: the neutral calibration and what it changes.
import fs from "node:fs";
import { JSDOM } from "jsdom";
const ROOT = process.argv[2] || "frontend";
let pass = 0, fail = 0;
function check(what, got, want) {
  const ok = JSON.stringify(got) === JSON.stringify(want);
  if (ok) { pass++; console.log(`  [PASS] ${what}`); }
  else { fail++; console.log(`  [FAIL] ${what}\n         want ${JSON.stringify(want)}\n          got ${JSON.stringify(got)}`); }
}
const tick = (ms = 15) => new Promise(r => setTimeout(r, ms));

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
  p[11] = [0.5 - w / 2, 0.6, 0, 0.99]; p[12] = [0.5 + w / 2, 0.6, 0, 0.99];
  p[15] = [0.3, 0.9, 0, 0.99]; p[16] = [0.7, 0.9, 0, 0.99];
  return p;
}

function boot() {
  const dom = new JSDOM(`<!doctype html><button id="rail-acct">a</button><div id="acct-menu"><button id="acct-add">add</button></div>`, { url: "http://localhost", runScripts: "dangerously", pretendToBeVisual: true });
  const { window } = dom;
  Object.defineProperty(window, "performance", { value: { now: () => 0 }, configurable: true });
  window.api = async () => ({ json: async () => ({ ready: true, models: {} }) });
  window.Worker = class { postMessage() {} terminate() {} };
  window.createImageBitmap = async () => ({ close() {} });
  window.navigator.mediaDevices = { getUserMedia: async () => { const t = { stop() {}, getSettings: () => ({}), addEventListener() {} }; return { getTracks: () => [t], getVideoTracks: () => [t] }; }, enumerateDevices: async () => [] };
  window.HTMLMediaElement.prototype.play = async function () {};
  for (const f of ["camera.js", "cuesdetect.js", "cues.js", "cuescalib.js", "cuespanel.js"]) {
    const s = window.document.createElement("script"); s.textContent = fs.readFileSync(`${ROOT}/js/features/${f}`, "utf8"); window.document.body.appendChild(s);
  }
  const s = window.document.createElement("script");
  s.textContent = "window.CAM = CAM; window.CUES = CUES; window.cuesPush = cuesPush; window.camStop = camStop; window.calStart = calStart; window.calStatus = calStatus; window.calClear = calClear; window.cuesSnapshot = cuesSnapshot; window.cuesReset = cuesReset;";
  window.document.body.appendChild(s);
  return { window, doc: window.document };
}
const btn = (d, label) => [...d.querySelectorAll("button")].find(b => b.textContent === label);
async function camOn(b) { b.doc.getElementById("acct-camera").click(); btn(b.doc, "Turn on camera").click(); await tick(30); }

// seconds of frames at 8 fps from time t0 (ms); fn(i) gives blend/yaw/pose options
function feed(b, sec, fn = () => ({}), t0 = 0) {
  let snap = null; const n = Math.round(sec * 8);
  for (let i = 0; i < n; i++) {
    const o = fn(i) || {};
    snap = b.window.cuesPush({ type: "result", t: t0 + i * 125, ms: 5, faces: o.faces ?? (o.noFace ? 0 : 1),
      face: o.noFace ? null : { blend: o.blend || {}, matrix: matrix(o.yaw || 0, 0, 0) }, pose: o.noPose ? null : pose(o.pose || {}) });
  }
  return snap;
}

console.log("\n-- starting");
{
  const b = boot();
  check("calibration needs the camera on", [b.window.calStart(), b.window.calStatus().state, b.window.calStatus().message], [false, "failed", "Turn the camera on first."]);
}

console.log("\n-- a good calibration");
{
  const b = boot(); await camOn(b);
  check("starts when the camera is on", b.window.calStart(), true);
  check("it says what to do", b.window.calStatus().message.includes("relax your face"), true);
  const rest = { blend: { mouthSmileLeft: 0.2, mouthSmileRight: 0.2, browDownLeft: 0.1, browDownRight: 0.1 }, yaw: 6, pose: { w: 0.22, noseY: 0.28 } };
  feed(b, 10, () => rest);
  const mid = b.window.calStatus();
  check("it counts down while running", [mid.state, mid.secondsLeft <= 11 && mid.secondsLeft >= 9], ["running", true]);
  feed(b, 12, () => rest, 10000);
  const st = b.window.calStatus();
  check("after 20 seconds it is done", [st.state, st.calibrated], ["done", true]);
  const base = b.window.CUES.baseline;
  check("the baseline holds the person's own rest values", [base.raw.smile, base.raw.brow_furrow, base.raw.yaw], [0.2, 0.1, 6]);
  check("it keeps the shoulder width and neck length", [base.shoulder, base.neck > 0], [0.22, true]);
  check("it holds numbers only", Object.values(base.raw).every(v => typeof v === "number") && Object.keys(base).sort().join(), "at,neck,raw,shoulder");
  // the same face now reads as neutral; before it would have read as a smile
  const after = feed(b, 4, () => rest, 25000);
  check("the resting smile no longer reads as a smile", after.cues.smile.level, "none");
  check("the snapshot says it is calibrated", after.calibrated, true);
  check("body cues use the baseline, not the last minute", after.provisional, false);
  const grin = feed(b, 4, () => ({ ...rest, blend: { ...rest.blend, mouthSmileLeft: 0.8, mouthSmileRight: 0.8 } }), 30000);
  check("a real smile still shows", ["medium", "strong"].includes(grin.cues.smile.level), true);
}

console.log("\n-- the same face, with and without a baseline");
{
  const smileBlend = { mouthSmileLeft: 0.28, mouthSmileRight: 0.28 };
  const a = boot(); await camOn(a);
  const noBase = feed(a, 5, () => ({ blend: smileBlend }));
  const b = boot(); await camOn(b);
  b.window.calStart();
  feed(b, 22, () => ({ blend: smileBlend }));
  const withBase = feed(b, 5, () => ({ blend: smileBlend }), 30000);
  check("without a baseline it reads as a smile", noBase.cues.smile.v > 0.2, true);
  check("a person who rests like that no longer reads as smiling", withBase.cues.smile.v < 0.1, true);
}

console.log("\n-- calibration that is refused");
{
  const rest = { blend: {}, pose: {} };
  let b = boot(); await camOn(b); b.window.calStart();
  feed(b, 22, (i) => (i % 2 ? { noFace: true } : rest));
  check("a face in view only half the time is refused", [b.window.calStatus().state, b.window.calStatus().message.includes("not in view")], ["failed", true]);
  check("no baseline is kept", b.window.CUES.baseline, null);

  b = boot(); await camOn(b); b.window.calStart();
  feed(b, 22, () => ({ ...rest, faces: 2 }));
  check("two faces in view are refused", [b.window.calStatus().state, b.window.calStatus().message.includes("More than one face")], ["failed", true]);

  b = boot(); await camOn(b); b.window.calStart();
  feed(b, 22, () => ({ blend: { mouthSmileLeft: 0.8, mouthSmileRight: 0.8 } }));
  check("a big smile as 'rest' is refused", [b.window.calStatus().state, b.window.calStatus().message.includes("smiling")], ["failed", true]);

  b = boot(); await camOn(b); b.window.calStart();
  feed(b, 22, () => ({ blend: { browDownLeft: 0.33, browDownRight: 0.33, mouthSmileLeft: 0.3, mouthSmileRight: 0.3 } }));
  check("a face that rests a little furrowed and smiling is accepted", b.window.calStatus().state, "done");

  b = boot(); await camOn(b); b.window.calStart();
  feed(b, 3, () => rest);
  check("a run under 20 seconds is still going", b.window.calStatus().state, "running");
  feed(b, 2.5, () => rest, 100000);
  check("20 seconds with almost no pictures read is refused", [b.window.calStatus().state, b.window.calStatus().message.startsWith("Too few")], ["failed", true]);
}

console.log("\n-- no body in view");
{
  const b = boot(); await camOn(b); b.window.calStart();
  feed(b, 22, () => ({ blend: {}, noPose: true }));
  check("face-only calibration still works", b.window.calStatus().state, "done");
  check("it has no shoulder baseline", b.window.CUES.baseline.shoulder, undefined);
  const s = feed(b, 8, () => ({ blend: {}, pose: { w: 0.2 } }), 40000);
  check("posture then falls back to the last minute", s.provisional, true);
}

console.log("\n-- clearing");
{
  const b = boot(); await camOn(b); b.window.calStart();
  feed(b, 22, () => ({ blend: {} }));
  b.window.calClear();
  check("reset removes the baseline", [b.window.CUES.baseline, b.window.calStatus().calibrated], [null, false]);
  b.window.calStart(); feed(b, 22, () => ({ blend: {} }), 60000);
  check("calibrated again", b.window.calStatus().calibrated, true);
  b.window.camStop(); await tick();
  check("turning the camera off drops the baseline", [b.window.CUES.baseline, b.window.calStatus().state], [null, "idle"]);
  const c = boot(); await camOn(c); c.window.calStart(); feed(c, 5, () => ({ blend: {} }));
  c.window.camStop(); await tick();
  check("stopping the camera mid-run cancels it", [c.window.calStatus().state, c.window.calStatus().message], ["idle", "The camera stopped."]);
}

console.log("\n-- the buttons in the cue panel");
{
  const b = boot(); await camOn(b);
  btn(b.doc, "Show cues").click();
  const panel = b.doc.querySelector(".cam-cues");
  check("the panel says it is not calibrated", panel.querySelector(".cam-cal-text").textContent.startsWith("Not calibrated"), true);
  check("it offers the 20 second calibration", !!btn(b.doc, "Calibrate (20 s)"), true);
  check("reset is hidden until there is a baseline", btn(b.doc, "Reset").hidden, true);
  check("the status line is announced politely", panel.querySelector(".cam-cal-text").getAttribute("role"), "status");
  btn(b.doc, "Calibrate (20 s)").click();
  feed(b, 5, () => ({ blend: {} }));
  check("while running the button says cancel and the line counts down", [!!btn(b.doc, "Cancel calibration"), panel.querySelector(".cam-cal-text").textContent.startsWith("Calibrating… ")], [true, true]);
  btn(b.doc, "Cancel calibration").click();
  check("cancel stops it", b.window.calStatus().state, "idle");
  btn(b.doc, "Calibrate (20 s)").click(); feed(b, 22, () => ({ blend: {} }), 20000);
  check("when done the button offers again and reset shows", [!!btn(b.doc, "Calibrate again"), btn(b.doc, "Reset").hidden], [true, false]);
  check("the head line says it is compared with your own rest", panel.querySelector(".cam-cues-head").textContent.includes("compared with your own rest"), true);
  btn(b.doc, "Reset").click();
  check("reset in the panel clears it", [b.window.CUES.baseline, panel.querySelector(".cam-cal-text").textContent.startsWith("Not calibrated")], [null, true]);
}

console.log("\n-- the page");
{
  const html = fs.readFileSync(`${ROOT}/index.html`, "utf8");
  const at = (n) => html.indexOf(`features/${n}.js`);
  check("cuescalib.js loads after cues.js and before cuespanel.js", at("cuescalib") > at("cues") && at("cuescalib") < at("cuespanel"), true);
  const css = fs.readFileSync(`${ROOT}/styles/camera.css`, "utf8");
  check("the new styles use tokens only", /#[0-9a-fA-F]{3,6}\b/.test(css), false);
}
console.log(`\n${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
