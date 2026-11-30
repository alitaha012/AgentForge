// Camera awareness C3: face and body detection, off the page's main thread.
// A classic worker (MediaPipe's loader needs importScripts here). It receives
// video frames as ImageBitmaps and answers with numbers only: face expression
// scores, a head-pose matrix and 33 body points. Nothing is stored or sent on.
//
// Messages in:  {type:"init", base, faceUrl, poseUrl}   {type:"frame", bitmap, t}   {type:"close"}
// Messages out: {type:"ready", delegate}  {type:"result", ...}  {type:"error", message}

let face = null, pose = null, lastT = 0, delegate = "CPU";

async function load(base, faceUrl, poseUrl) {
  importScripts(base + "vision_bundle.js");
  const V = self.Vision;
  const files = await V.FilesetResolver.forVisionTasks(base + "wasm");
  const fetchModel = async (u) => {
    const r = await fetch(u, { credentials: "same-origin" });
    if (!r.ok) throw new Error("model download failed (" + r.status + ")");
    return new Uint8Array(await r.arrayBuffer());
  };
  const [faceBuf, poseBuf] = await Promise.all([fetchModel(faceUrl), fetchModel(poseUrl)]);
  // The GPU needs OffscreenCanvas in a worker; if it cannot start, use the CPU.
  const make = async (kind, buf, extra) => {
    for (const d of ["GPU", "CPU"]) {
      try {
        const o = await kind.createFromOptions(files, {
          baseOptions: { modelAssetBuffer: buf, delegate: d }, runningMode: "VIDEO", ...extra });
        return { o, d };
      } catch (e) { if (d === "CPU") throw e; }
    }
  };
  const f = await make(V.FaceLandmarker, faceBuf,
    { numFaces: 2, outputFaceBlendshapes: true, outputFacialTransformationMatrixes: true });
  const p = await make(V.PoseLandmarker, poseBuf, { numPoses: 1 });
  face = f.o; pose = p.o; delegate = f.d === "GPU" && p.d === "GPU" ? "GPU" : "CPU";
}

// With several faces in view, the largest one (nearest the camera) is the person.
function biggest(faces) {
  let best = 0, area = -1;
  (faces || []).forEach((lm, i) => {
    let x0 = 1, x1 = 0, y0 = 1, y1 = 0;
    for (const p of lm) { if (p.x < x0) x0 = p.x; if (p.x > x1) x1 = p.x; if (p.y < y0) y0 = p.y; if (p.y > y1) y1 = p.y; }
    const a = (x1 - x0) * (y1 - y0);
    if (a > area) { area = a; best = i; }
  });
  return best;
}

function blend(r, i) {
  const out = {};
  const cats = r.faceBlendshapes && r.faceBlendshapes[i] && r.faceBlendshapes[i].categories;
  if (cats) for (const c of cats) out[c.categoryName] = Math.round(c.score * 1000) / 1000;
  return out;
}

function run(bitmap, t) {
  const ts = Math.max(t, lastT + 1); lastT = ts;       // MediaPipe needs rising timestamps
  const t0 = performance.now();
  const fr = face.detectForVideo(bitmap, ts);
  const pr = pose.detectForVideo(bitmap, ts);
  const fi = biggest(fr.faceLandmarks);
  const m = fr.facialTransformationMatrixes && fr.facialTransformationMatrixes[fi];
  const lm = pr.landmarks && pr.landmarks[0];
  return {
    type: "result", t: ts, ms: Math.round(performance.now() - t0),
    faces: (fr.faceLandmarks || []).length,
    face: (fr.faceLandmarks && fr.faceLandmarks[fi]) ? { blend: blend(fr, fi), matrix: m ? Array.from(m.data) : null } : null,
    pose: lm ? lm.map(p => [Math.round(p.x * 1e4) / 1e4, Math.round(p.y * 1e4) / 1e4, Math.round(p.z * 1e4) / 1e4, Math.round((p.visibility || 0) * 100) / 100]) : null,
  };
}

self.onmessage = async (e) => {
  const m = e.data || {};
  if (m.type === "init") {
    try { await load(m.base, m.faceUrl, m.poseUrl); self.postMessage({ type: "ready", delegate }); }
    catch (err) { self.postMessage({ type: "error", message: String((err && err.message) || err).slice(0, 200) }); }
  } else if (m.type === "frame") {
    try {
      if (face && pose) self.postMessage(run(m.bitmap, m.t));
      else self.postMessage({ type: "result", t: m.t, ms: 0, faces: 0, face: null, pose: null });
    } catch (err) { self.postMessage({ type: "error", message: String((err && err.message) || err).slice(0, 200) }); }
    finally { try { m.bitmap && m.bitmap.close && m.bitmap.close(); } catch { /* already closed */ } }
  } else if (m.type === "close") {
    try { face && face.close(); pose && pose.close(); } catch { /* ignore */ }
    face = pose = null; self.close();
  }
};
