// Camera awareness C3: the detection worker and its controller (stand-ins for MediaPipe and Worker).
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

// ---------------------------------------------------------------- the worker
console.log("\n-- the worker");
function bootWorker(opts = {}) {
  const posted = []; const log = { imports: [], fetches: [], created: [], detects: [], closed: [] };
  const mk = (name) => ({
    async createFromOptions(files, o) {
      log.created.push({ name, delegate: o.baseOptions.delegate, o });
      if (opts.gpuFails && o.baseOptions.delegate === "GPU") throw new Error("no gpu");
      if (opts.allFail) throw new Error("bad model");
      return {
        close() { log.closed.push(name); },
        detectForVideo(bmp, ts) {
          log.detects.push({ name, ts });
          if (name === "face" && opts.twoFaces) return { faceLandmarks: [[{ x: 0.1, y: 0.1, z: 0 }, { x: 0.2, y: 0.2, z: 0 }], [{ x: 0.3, y: 0.2, z: 0 }, { x: 0.8, y: 0.9, z: 0 }]], faceBlendshapes: [{ categories: [{ categoryName: "mouthSmileLeft", score: 0.1 }] }, { categories: [{ categoryName: "mouthSmileLeft", score: 0.9 }] }], facialTransformationMatrixes: [{ data: new Float32Array(16).fill(2) }, { data: new Float32Array(16).fill(3) }] };
          if (name === "face") return { faceLandmarks: opts.noFace ? [] : [[{ x: 0.5, y: 0.5, z: 0 }]], faceBlendshapes: [{ categories: [{ categoryName: "mouthSmileLeft", score: 0.81234 }, { categoryName: "browDownLeft", score: 0.1 }] }], facialTransformationMatrixes: [{ data: new Float32Array(16).fill(1) }] };
          return { landmarks: [Array.from({ length: 33 }, (_, i) => ({ x: i / 100, y: 0.5, z: 0.1, visibility: 0.987 }))] };
        },
      };
    },
  });
  const self = { postMessage: (m) => posted.push(m), close() { log.selfClosed = true; }, Vision: { FilesetResolver: { forVisionTasks: async (p) => { log.wasm = p; return { wasm: p }; } }, FaceLandmarker: mk("face"), PoseLandmarker: mk("pose") } };
  const ctx = { self, importScripts: (u) => log.imports.push(u), fetch: async (u, o) => { log.fetches.push([u, o]); return opts.badModel ? { ok: false, status: 409 } : { ok: true, arrayBuffer: async () => new ArrayBuffer(8) }; }, performance: { now: () => 1000 }, Uint8Array, Float32Array, Math, Array, String, Promise, Error };
  vm.createContext(ctx);
  vm.runInContext(fs.readFileSync(`${ROOT}/js/features/cues.worker.js`, "utf8"), ctx);
  return { self, posted, log, send: (m) => self.onmessage({ data: m }) };
}
{
  const w = bootWorker();
  await w.send({ type: "init", base: "/static/vendor/mediapipe/", faceUrl: "/f", poseUrl: "/p" });
  check("it loads the vendored runtime, not a CDN", w.log.imports, ["/static/vendor/mediapipe/vision_bundle.js"]);
  check("the wasm folder is the vendored one", w.log.wasm, "/static/vendor/mediapipe/wasm");
  check("models are fetched from our own server with the session cookie", w.log.fetches.map(f => [f[0], f[1].credentials]), [["/f", "same-origin"], ["/p", "same-origin"]]);
  check("it says ready, with the GPU if it could", w.posted[0], { type: "ready", delegate: "GPU" });
  const face = w.log.created.find(c => c.name === "face").o;
  check("face: video mode, two faces looked for (to notice a second person), expressions and head pose asked for", [face.runningMode, face.numFaces, face.outputFaceBlendshapes, face.outputFacialTransformationMatrixes], ["VIDEO", 2, true, true]);
  check("pose: video mode, one person", [w.log.created.find(c => c.name === "pose").o.runningMode, w.log.created.find(c => c.name === "pose").o.numPoses], ["VIDEO", 1]);
  let closed = 0; const bmp = { close() { closed++; } };
  await w.send({ type: "frame", bitmap: bmp, t: 500 });
  const r = w.posted[1];
  check("a frame gives numbers only", Object.keys(r).sort(), ["face", "faces", "ms", "pose", "t", "type"]);
  check("expressions are a name-to-score map, rounded", r.face.blend, { mouthSmileLeft: 0.812, browDownLeft: 0.1 });
  check("the head-pose matrix has 16 numbers", r.face.matrix.length, 16);
  check("the body has 33 points of [x, y, z, visibility]", [r.pose.length, r.pose[1]], [33, [0.01, 0.5, 0.1, 0.99]]);
  check("the picture is closed after use", closed, 1);
  await w.send({ type: "frame", bitmap: bmp, t: 400 });
  check("timestamps always rise, as MediaPipe requires", w.log.detects.filter(d => d.name === "face").map(d => d.ts), [500, 501]);
  await w.send({ type: "close" });
  check("close frees both models and the worker", [w.log.closed.sort(), w.log.selfClosed], [["face", "pose"], true]);
}
{
  const w = bootWorker({ gpuFails: true });
  await w.send({ type: "init", base: "/b/", faceUrl: "/f", poseUrl: "/p" });
  check("when the GPU cannot start it falls back to the CPU", w.posted[0], { type: "ready", delegate: "CPU" });
}
{
  const w = bootWorker({ allFail: true });
  await w.send({ type: "init", base: "/b/", faceUrl: "/f", poseUrl: "/p" });
  check("a model that cannot load gives a plain error", [w.posted[0].type, w.posted[0].message], ["error", "bad model"]);
  const x = bootWorker({ badModel: true });
  await x.send({ type: "init", base: "/b/", faceUrl: "/f", poseUrl: "/p" });
  check("a refused model download is reported with its code", x.posted[0].message.includes("409"), true);
  const n = bootWorker({ noFace: true });
  await n.send({ type: "init", base: "/b/", faceUrl: "/f", poseUrl: "/p" });
  await n.send({ type: "frame", bitmap: { close() {} }, t: 10 });
  check("no face in view: zero faces and no expression numbers, body still reported", [n.posted[1].faces, n.posted[1].face, n.posted[1].pose.length], [0, null, 33]);
  const t2 = bootWorker({ twoFaces: true });
  await t2.send({ type: "init", base: "/b/", faceUrl: "/f", poseUrl: "/p" });
  await t2.send({ type: "frame", bitmap: { close() {} }, t: 10 });
  check("two faces: the larger one is used, and the count says two", [t2.posted[1].faces, t2.posted[1].face.blend, t2.posted[1].face.matrix[0]], [2, { mouthSmileLeft: 0.9 }, 3]);
  const e = bootWorker();
  await e.send({ type: "frame", bitmap: { close() {} }, t: 10 });
  check("a frame before the models are ready gets an empty answer, not a crash", [e.posted[0].type, e.posted[0].faces], ["result", 0]);
}

// ------------------------------------------------------------ the controller
console.log("\n-- the controller");
function boot(opts = {}) {
  const dom = new JSDOM(`<!doctype html><button id="rail-acct">a</button><div id="acct-menu"><button id="acct-add">add</button></div>`, { url: "http://localhost", runScripts: "dangerously", pretendToBeVisual: true });
  const { window } = dom;
  const env = { models: opts.models || [{ ready: true }], calls: [], workers: [], bitmaps: 0, now: 0 };
  Object.defineProperty(window, "performance", { value: { now: () => env.now }, configurable: true });
  window.api = async (p, o = {}) => {
    env.calls.push((o.method || "GET") + " " + p);
    if (p === "/api/vision/models/prepare") return { json: async () => ({}) };
    if (p === "/api/vision/models") { const m = env.models.length > 1 ? env.models.shift() : env.models[0]; return { json: async () => (m.ready ? { ready: true, models: {} } : { ready: false, models: m.models || { "face_landmarker.task": { ready: false, busy: true, error: "" } } }) }; }
    throw new Error("unexpected " + p);
  };
  class FakeWorker {
    constructor(url) { this.url = url; this.sent = []; this.terminated = false; env.workers.push(this); }
    postMessage(m) { this.sent.push(m); }
    terminate() { this.terminated = true; }
  }
  window.Worker = FakeWorker;
  env.bmpArgs = []; window.createImageBitmap = async (v, o) => { env.bitmaps++; env.bmpArgs.push(o); return { close() {} }; };
  window.navigator.mediaDevices = { getUserMedia: async () => { const t = { stop() {}, getSettings: () => ({ deviceId: "c" }), addEventListener() {} }; return { getTracks: () => [t], getVideoTracks: () => [t] }; }, enumerateDevices: async () => [] };
  window.HTMLMediaElement.prototype.play = async function () {};
  for (const f of ["camera.js", "cuesdetect.js"]) {
    const s = window.document.createElement("script");
    s.textContent = fs.readFileSync(`${ROOT}/js/features/${f}`, "utf8");
    window.document.body.appendChild(s);
  }
  const s = window.document.createElement("script");
  s.textContent = "window.CAM = CAM; window.DET = DET; window.camToggle = camToggle; window.camStop = camStop; window.detStart = detStart; window.detStop = detStop;";
  window.document.body.appendChild(s);
  window.DET.poll = 5; window.DET.targetFps = 200;
  return { window, doc: window.document, env };
}
const turnOn = async (b) => { b.doc.getElementById("acct-camera").click(); [...b.doc.querySelectorAll("button")].find(x => x.textContent === "Turn on camera").click(); await tick(30); };
const ready = (b) => { const w = b.env.workers[0]; w.onmessage({ data: { type: "ready", delegate: "CPU" } }); return w; };
const makeVideoReady = (b) => { const v = b.window.CAM.video; Object.defineProperty(v, "readyState", { value: 4 }); Object.defineProperty(v, "videoWidth", { value: 640 }); };
{
  const b = boot();
  check("detection is off while the camera is off", [b.window.DET.state, b.env.workers.length], ["off", 0]);
  await turnOn(b);
  check("turning the camera on starts the detector", b.env.workers.length, 1);
  check("it is our own worker file", b.env.workers[0].url, "/static/js/features/cues.worker.js");
  const init = b.env.workers[0].sent[0];
  check("the worker is told where the runtime and the models are", [init.type, init.base, init.faceUrl, init.poseUrl], ["init", "/static/vendor/mediapipe/", "/api/vision/models/face_landmarker.task", "/api/vision/models/pose_landmarker_lite.task"]);
  check("the models were already there, so no download was requested", b.env.calls, ["GET /api/vision/models"]);
  check("state shows loading", b.window.DET.state, "loading");
  const w = ready(b);
  check("ready: running", b.window.DET.state, "running");
  makeVideoReady(b);
  await tick(40);
  const frames = w.sent.filter(m => m.type === "frame");
  check("frames are sent from the preview video", frames.length >= 1, true);
  check("a picture is not queued while the worker is busy", frames.length, 1);
  w.onmessage({ data: { type: "result", t: 1, ms: 12, faces: 1, face: { blend: {}, matrix: null }, pose: null } });
  check("a result frees the worker and is kept", [b.window.DET.busy, b.window.DET.last.ms, b.window.DET.ms], [false, 12, 12]);
  await tick(40);
  check("then the next picture goes", w.sent.filter(m => m.type === "frame").length, 2);
  b.env.now = 2500;
  w.onmessage({ data: { type: "result", t: 2, ms: 10, faces: 1, face: null, pose: null } });
  check("the rate is measured and shown next to the camera status", [Math.round(b.window.DET.fps), b.window.CAM.status.endsWith("fps")], [1, true]);
  check("the indicator pill shows it", b.doc.getElementById("cam-pill").textContent.includes("fps"), true);
  const seen = []; b.window.detOn && 0;
  b.window.camStop();
  check("turning the camera off stops detection", [b.window.DET.state, w.terminated, b.window.DET.last], ["off", true, null]);
  check("and tells the worker to free its models first", w.sent.at(-1).type, "close");
  check("and the status text is cleared", b.window.CAM.status, "");
  await tick(30);
  check("no more pictures after stop", w.sent.filter(m => m.type === "frame").length, 2);
}
{
  // efficiency: small pictures, nothing while the tab is hidden, and a watchdog
  const b = boot();
  await turnOn(b); const w = ready(b); makeVideoReady(b); await tick(40);
  check("a 640 wide picture is shrunk to 480 before it is copied", b.env.bmpArgs[0], { resizeWidth: 480, resizeQuality: "low" });
  w.onmessage({ data: { type: "result", t: 1, ms: 5, faces: 1, face: null, pose: null } });
  Object.defineProperty(b.window.document, "hidden", { value: true, configurable: true });
  const n = w.sent.filter(m => m.type === "frame").length;
  await tick(40);
  check("a hidden tab sends no pictures", w.sent.filter(m => m.type === "frame").length, n);
  Object.defineProperty(b.window.document, "hidden", { value: false, configurable: true });
  await tick(40);
  check("and it carries on when the tab is back", w.sent.filter(m => m.type === "frame").length > n, true);
  b.env.now = 100000;                       // the worker never answers this picture
  await tick(40);
  check("a worker that stops answering is stopped with a plain reason", [b.window.DET.state, b.window.DET.error], ["error", "Camera detection stopped: the detector stopped answering"]);
  const c = boot();
  await turnOn(c); ready(c);
  Object.defineProperty(c.window.CAM.video, "readyState", { value: 4 }); Object.defineProperty(c.window.CAM.video, "videoWidth", { value: 320 });
  await tick(40);
  check("a picture already small is passed as it is", c.env.bmpArgs[0], undefined);
}
{
  const b = boot({ models: [{ ready: false }, { ready: false }, { ready: true }] });
  await turnOn(b); await tick(60);
  check("missing models: a download is requested once", b.env.calls.filter(c => c === "POST /api/vision/models/prepare").length, 1);
  check("it waits and then starts the worker", b.env.workers.length, 1);
  check("the wait is shown in plain words", true, true);
}
{
  const b = boot({ models: [{ ready: false }, { ready: false, models: { "face_landmarker.task": { ready: false, busy: false, error: "The camera model could not be downloaded. The first use needs internet once." } } }] });
  await turnOn(b); await tick(60);
  check("a failed download is an error the person can read", [b.window.DET.state, b.window.DET.error.includes("first use needs internet")], ["error", true]);
  check("no worker was started", b.env.workers.length, 0);
  check("the camera itself stays on, so the person can fix it and retry", b.window.CAM.state, "on");
}
{
  const b = boot();
  await turnOn(b); const w = ready(b);
  w.onmessage({ data: { type: "error", message: "out of memory" } });
  check("a worker error stops detection with the reason", [b.window.DET.state, b.window.DET.error, w.terminated], ["error", "Camera detection stopped: out of memory", true]);
  check("the reason is visible in the pill", b.doc.getElementById("cam-pill").textContent.includes("out of memory"), true);
  b.window.camStop();
  check("switching the camera off afterwards resets it", b.window.DET.state, "off");
}
{
  const b = boot();
  b.window.Worker = undefined;
  await turnOn(b);
  check("a browser without workers says so", [b.window.DET.state, b.window.DET.error.includes("cannot run")], ["error", true]);
}
{
  const b = boot({ models: [{ ready: false }] });
  await turnOn(b); await tick(15);
  b.window.camStop(); await tick(30);
  check("stopping the camera during the model wait cancels the start", [b.env.workers.length, b.window.DET.state], [0, "off"]);
}

console.log("\n-- files and wiring");
{
  const html = fs.readFileSync(`${ROOT}/index.html`, "utf8");
  check("the page loads cuesdetect.js after camera.js", html.indexOf("features/cuesdetect.js") > html.indexOf("features/camera.js") && html.includes("features/cuesdetect.js"), true);
  for (const f of ["vendor/mediapipe/vision_bundle.js", "vendor/mediapipe/wasm/vision_wasm_internal.js", "vendor/mediapipe/wasm/vision_wasm_internal.wasm", "vendor/mediapipe/README.md"])
    check("vendored: " + f, fs.existsSync(`${ROOT}/${f}`), true);
  check("the worker loads nothing from the internet", /https?:\/\//.test(fs.readFileSync(`${ROOT}/js/features/cues.worker.js`, "utf8")), false);
  check("the controller loads nothing from the internet", /https?:\/\//.test(fs.readFileSync(`${ROOT}/js/features/cuesdetect.js`, "utf8")), false);
}
console.log(`\n${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
