// Camera awareness C3: runs the detection worker while the camera is on.
// It takes about 8 pictures a second from the camera preview, hands them to the
// worker and passes the numbers that come back to whoever listens (DET.last).
// A picture is skipped, never queued, when the worker is still busy, so a slow
// computer gets a lower rate instead of a growing delay.

const DET = {
  state: "off",          // off | loading | running | error
  worker: null, busy: false, timer: null, token: 0,
  fps: 0, ms: 0, delegate: "", last: null, error: "",
  targetFps: 8, base: "/static/vendor/mediapipe/",
  width: 480,            // pictures are shrunk to this width before they go to the worker
  stuckMs: 5000,         // a worker that has not answered for this long is stopped
  sentAt: -1,
  frames: 0, windowStart: 0, listeners: [],
  poll: 1500, maxWaitMs: 10 * 60 * 1000,
};
function detOn(fn) { DET.listeners.push(fn); }
function detEmit() { for (const f of DET.listeners) { try { f(DET); } catch { /* a listener must not stop detection */ } } }

function detStatus() {
  if (DET.state === "loading") return DET.note || "starting";
  if (DET.state === "running") return DET.fps ? DET.fps.toFixed(0) + " fps" : "looking";
  if (DET.state === "error") return DET.error;
  return "";
}

function detPush(state, note) {
  DET.state = state; DET.note = note || "";
  if (typeof CAM !== "undefined") { CAM.status = detStatus(); if (typeof camRender === "function") camRender(); }
  detEmit();
}

// The server fetches the two models once; wait for them here.
async function detModels(token) {
  const get = async () => (await api("/api/vision/models")).json();
  let s = await get();
  if (s.ready) return true;
  await api("/api/vision/models/prepare", { method: "POST" });
  const until = Date.now() + DET.maxWaitMs;
  while (Date.now() < until) {
    if (token !== DET.token) return false;
    detPush("loading", "downloading the camera models, first time only");
    await new Promise(r => setTimeout(r, DET.poll));
    s = await get();
    if (s.ready) return true;
    const bad = Object.values(s.models || {}).find(m => m.error && !m.busy);
    if (bad) throw new Error(bad.error);
  }
  throw new Error("The camera models took too long to download.");
}

async function detStart() {
  if (DET.state === "loading" || DET.state === "running") return;
  const token = ++DET.token;
  detPush("loading", "starting");
  try {
    if (!(await detModels(token))) return;
    if (token !== DET.token) return;
    const W = typeof Worker === "function" ? Worker : null;
    if (!W) throw new Error("This browser cannot run the camera detection.");
    const w = new W("/static/js/features/cues.worker.js");
    DET.worker = w;
    w.onmessage = (e) => detMessage(e.data, token);
    w.onerror = (e) => detFail(e && e.message ? e.message : "the detection worker stopped", token);
    detPush("loading", "loading the detector");
    w.postMessage({ type: "init", base: DET.base,
      faceUrl: "/api/vision/models/face_landmarker.task", poseUrl: "/api/vision/models/pose_landmarker_lite.task" });
  } catch (err) { detFail((err && err.message) || String(err), token); }
}

function detMessage(m, token) {
  if (token !== DET.token) return;
  if (m.type === "ready") {
    DET.delegate = m.delegate; DET.frames = 0; DET.windowStart = performance.now();
    detPush("running"); detLoop(token);
  } else if (m.type === "result") {
    DET.busy = false; DET.sentAt = -1; DET.last = m; DET.ms = m.ms; DET.frames++;
    const now = performance.now();
    if (now - DET.windowStart >= 2000) {
      DET.fps = DET.frames * 1000 / (now - DET.windowStart);
      DET.frames = 0; DET.windowStart = now;
      detPush("running");
    } else detEmit();
  } else if (m.type === "error") detFail(m.message, token);
}

function detLoop(token) {
  if (token !== DET.token || DET.state !== "running") return;
  const v = typeof CAM !== "undefined" ? CAM.video : null;
  if (DET.busy && DET.sentAt >= 0 && performance.now() - DET.sentAt > DET.stuckMs) { detFail("the detector stopped answering", token); return; }
  // a tab nobody is looking at is not worth the battery
  const hidden = typeof document !== "undefined" && document.hidden;
  if (!hidden && !DET.busy && v && v.readyState >= 2 && v.videoWidth > 0 && typeof createImageBitmap === "function") {
    DET.busy = true; DET.sentAt = performance.now();
    // the models look at a small picture anyway; a smaller one is cheaper to copy and to read
    const shrink = v.videoWidth > DET.width ? { resizeWidth: DET.width, resizeQuality: "low" } : undefined;
    createImageBitmap(v, shrink).then(bmp => {
      if (token !== DET.token || !DET.worker) { bmp.close && bmp.close(); return; }
      DET.worker.postMessage({ type: "frame", bitmap: bmp, t: performance.now() }, [bmp]);
    }).catch(() => { DET.busy = false; DET.sentAt = -1; });
  }
  DET.timer = setTimeout(() => detLoop(token), 1000 / DET.targetFps);
}

function detFail(message, token) {
  if (token !== undefined && token !== DET.token) return;
  detTeardown();
  DET.error = "Camera detection stopped: " + message;
  detPush("error");
}

function detTeardown() {
  DET.token++;
  clearTimeout(DET.timer); DET.timer = null;
  if (DET.worker) { try { DET.worker.postMessage({ type: "close" }); DET.worker.terminate(); } catch { /* gone */ } DET.worker = null; }
  DET.busy = false; DET.sentAt = -1; DET.last = null; DET.fps = 0; DET.ms = 0;
}

function detStop() {
  const was = DET.state;
  detTeardown();
  DET.error = "";
  if (was !== "off") detPush("off");
}

// Follow the camera switch: run while it is on, stop when it goes off.
if (typeof camOn === "function") {
  camOn((state) => {
    if (state === "on") detStart();
    else if (state === "off" || state === "error") detStop();
  });
}
