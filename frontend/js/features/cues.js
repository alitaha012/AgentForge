// Camera awareness, step C4: from the detector's numbers to named cues.
//
// Input: one detector result per frame (see cues.worker.js): face expression
// scores ("blendshapes", 0 to 1), a 4x4 head-pose matrix and 33 body points.
// Output: a few plain cues, each with a strength from 0 to 1 and a word
// (none, low, medium, strong). These describe what the body is doing, not what
// the person feels. Nothing here touches the page, the network or storage, so
// it is the same code in the browser and in the tests.
//
// How a cue is made:
//   1. a raw number (for example the mean of the two smile scores);
//   2. minus the person's own neutral value, once C5 has measured it;
//   3. scaled between a "barely" value and a "clearly" value;
//   4. smoothed over about a second, so one noisy frame cannot show;
//   5. head gestures (nod, shake) come from turning points in the head angle,
//      not from the angle itself, and are held briefly after they happen.
// The cut-off numbers are first estimates; the live cue panel exists so they
// can be checked against a real face and adjusted.

const CUE_NAMES = ["smile", "frown", "brow_furrow", "brow_raise", "eyes_heavy",
  "looking_away", "looking_down", "head_tilt", "head_nod", "head_shake",
  "lean_in", "lean_back", "slump", "hand_to_face", "fidget"];

const CUE_SCALE = {            // [barely, clearly] on the raw number
  smile: [0.15, 0.6], frown: [0.1, 0.4], brow_furrow: [0.15, 0.55], brow_raise: [0.1, 0.5],
  gaze_side: [0.25, 0.7], gaze_down: [0.25, 0.7], yaw: [20, 40], roll: [8, 25],
  fidget: [0.05, 0.4],
};
const CUE_TAU = 0.8;           // seconds of smoothing
const CUE_HOLD = 1.2;          // seconds a head gesture takes to fade
const CUE_LOST = 1.0;          // seconds without a face before face cues go unknown
const CUE_KEEP = 12;           // seconds of history kept for windows
const CUE_MIN_VIS = 0.5;       // a body point below this is not trusted

const CUES = {
  last: null, listeners: [], seen: null,
  baseline: null,              // set by C5: { raw: {smile: 0.05, ...}, shoulder: w, neck: n }
  S: null,
};

function cuesReset() {
  CUES.S = {
    t: 0, present: false, lostAt: 0,
    ema: {}, hold: {}, raw: {},
    hist: [], head: [], blinks: [], eyes: [], blinking: false, lastBlink: -9,
    shW: [], neck: [], prev: null, fid: 0, born: 0,
  };
  CUES.last = null;
}
cuesReset();

function cuesOn(fn) { CUES.listeners.push(fn); }
function cuesSetBaseline(b) { CUES.baseline = b || null; }
function cuesGetBaseline() { return CUES.baseline; }

const clamp01 = (x) => Math.max(0, Math.min(1, x));
const mean = (a) => a.reduce((s, x) => s + x, 0) / (a.length || 1);
const rad2deg = 180 / Math.PI;
function scale(raw, [lo, hi]) { return clamp01((raw - lo) / (hi - lo)); }

function cuesLevel(v) {
  if (v === null || v === undefined) return null;
  return v >= 0.75 ? "strong" : v >= 0.5 ? "medium" : v >= 0.25 ? "low" : "none";
}

// Head angles in degrees from the 4x4 matrix (16 numbers, column by column).
// Columns are normalised first, so a scale in the matrix does not matter.
function cuesHeadAngles(m) {
  if (!m || m.length < 16) return null;
  const col = (c) => { const x = m[c * 4], y = m[c * 4 + 1], z = m[c * 4 + 2]; const n = Math.hypot(x, y, z) || 1; return [x / n, y / n, z / n]; };
  const c0 = col(0), c1 = col(1), c2 = col(2);
  const r = [[c0[0], c1[0], c2[0]], [c0[1], c1[1], c2[1]], [c0[2], c1[2], c2[2]]];  // r[row][col]
  return {
    pitch: Math.asin(Math.max(-1, Math.min(1, -r[1][2]))) * rad2deg,
    yaw: Math.atan2(r[0][2], r[2][2]) * rad2deg,
    roll: Math.atan2(r[1][0], r[1][1]) * rad2deg,
  };
}

// Turning points of a smoothed signal. A point counts only once the signal has
// moved back by at least `h` degrees, so jitter is not a turn.
function cuesTurns(vals, h) {
  if (vals.length < 3) return [];
  const sm = vals.map((_, i) => mean(vals.slice(Math.max(0, i - 1), i + 2)));
  const ext = []; let dir = 0, top = sm[0], lo = sm[0];
  for (let i = 1; i < sm.length; i++) {
    const v = sm[i];
    if (v > top) top = v;
    if (v < lo) lo = v;
    if (dir >= 0 && top - v >= h) { ext.push(top); dir = -1; lo = v; }
    else if (dir <= 0 && v - lo >= h) { ext.push(lo); dir = 1; top = v; }
  }
  return ext;
}

// How gesture-like a head angle series is: back-and-forth swings of a clear size.
function cuesSwing(vals) {
  const ext = cuesTurns(vals, 1.5);
  const swings = [];
  for (let i = 1; i < ext.length; i++) swings.push(Math.abs(ext[i] - ext[i - 1]));
  const big = swings.filter(s => s >= 3.5);
  if (big.length < 2) return { strength: 0, size: 0 };          // one swing is a move, not a nod
  const size = mean(big);
  return { strength: clamp01(big.length / 3) * clamp01(size / 10), size };
}

function ptOk(p) { return p && (p[3] === undefined || p[3] >= CUE_MIN_VIS); }

function cuesRaw(face, angles) {
  const b = (face && face.blend) || {};
  const g = (n) => b[n] || 0;
  const down = (g("eyeLookDownLeft") + g("eyeLookDownRight")) / 2;
  const up = (g("eyeLookUpLeft") + g("eyeLookUpRight")) / 2;
  const side = ((g("eyeLookOutLeft") + g("eyeLookInRight")) - (g("eyeLookInLeft") + g("eyeLookOutRight"))) / 2;
  return {
    smile: (g("mouthSmileLeft") + g("mouthSmileRight")) / 2,
    frown: (g("mouthFrownLeft") + g("mouthFrownRight")) / 2,
    brow_furrow: (g("browDownLeft") + g("browDownRight")) / 2,
    brow_raise: Math.max(g("browInnerUp"), (g("browOuterUpLeft") + g("browOuterUpRight")) / 2),
    blink: (g("eyeBlinkLeft") + g("eyeBlinkRight")) / 2,
    blink_min: Math.min(g("eyeBlinkLeft"), g("eyeBlinkRight")),   // a wink is not a blink
    gaze_side: Math.abs(side),
    gaze_down: Math.max(0, down - up),
    yaw: angles ? Math.abs(angles.yaw) : 0,
    roll: angles ? Math.abs(angles.roll) : 0,
  };
}

function smooth(S, name, target, dt) {
  if (target === null) { delete S.ema[name]; return null; }
  const a = 1 - Math.exp(-dt / CUE_TAU);
  S.ema[name] = S.ema[name] === undefined ? target * a : S.ema[name] + (target - S.ema[name]) * a;
  return S.ema[name];
}

function holdUp(S, name, target, dt) {
  const prev = (S.hold[name] || 0) * Math.exp(-dt / CUE_HOLD);
  S.hold[name] = Math.max(target, prev);
  return S.hold[name];
}

function median(a) { const s = [...a].sort((x, y) => x - y); const n = s.length; return n ? (n % 2 ? s[(n - 1) / 2] : (s[n / 2 - 1] + s[n / 2]) / 2) : 0; }

// One detector result in; the snapshot is stored and passed to listeners.
function cuesPush(r) {
  const S = CUES.S;
  const t = r.t / 1000;
  const dt = S.t ? Math.min(1, Math.max(0.01, t - S.t)) : 0.125;
  if (!S.born) S.born = t;
  S.t = t;
  const base = (CUES.baseline && CUES.baseline.raw) || {};
  const cues = {};
  const hasFace = !!(r.face && r.face.blend);
  if (hasFace) { S.present = true; S.lostAt = 0; } else if (S.present) { S.lostAt = S.lostAt || t; if (t - S.lostAt > CUE_LOST) S.present = false; }
  const faceOk = hasFace || (S.present && t - S.lostAt <= CUE_LOST);

  // ---- face cues
  if (hasFace) {
    const angles = cuesHeadAngles(r.face.matrix);
    const raw = cuesRaw(r.face, angles);
    S.raw = raw;
    const adj = (n) => Math.max(0, raw[n] - (base[n] || 0));
    for (const n of ["smile", "frown", "brow_furrow", "brow_raise"]) cues[n] = smooth(S, n, scale(adj(n), CUE_SCALE[n]), dt);
    cues.looking_away = smooth(S, "looking_away", Math.max(scale(adj("gaze_side"), CUE_SCALE.gaze_side), scale(adj("yaw"), CUE_SCALE.yaw)), dt);
    cues.looking_down = smooth(S, "looking_down", scale(adj("gaze_down"), CUE_SCALE.gaze_down), dt);
    cues.head_tilt = smooth(S, "head_tilt", scale(adj("roll"), CUE_SCALE.roll), dt);

    // blinks: a closing past 0.5 is one blink; long closure shows as heavy eyes
    const closed = raw.blink_min > 0.45;
    if (closed && !S.blinking && t - S.lastBlink > 0.15) { S.blinks.push(t); S.lastBlink = t; }
    S.blinking = closed;
    S.blinks = S.blinks.filter(x => t - x <= 60);
    S.eyes.push([t, closed ? 1 : 0]); S.eyes = S.eyes.filter(e => t - e[0] <= 6);
    const frac = mean(S.eyes.map(e => e[1]));
    cues.eyes_heavy = smooth(S, "eyes_heavy", S.eyes.length >= 10 ? clamp01(frac / 0.4) : 0, dt);

    // head gestures
    if (angles) {
      S.head.push({ t, pitch: angles.pitch, yaw: angles.yaw });
      S.head = S.head.filter(h => t - h.t <= 1.6);
      const gazeSide = raw.gaze_side;
      const p = cuesSwing(S.head.map(h => h.pitch)), y = cuesSwing(S.head.map(h => h.yaw));
      // a shake with the eyes sweeping along is looking around, not "no"
      const nod = p.strength > 0 && y.size < 0.6 * p.size ? p.strength : 0;
      const shake = y.strength > 0 && p.size < 0.6 * y.size && gazeSide < 0.5 ? y.strength : 0;
      cues.head_nod = holdUp(S, "head_nod", nod, dt);
      cues.head_shake = holdUp(S, "head_shake", shake, dt);
    }
  } else if (!faceOk) {
    for (const n of ["smile", "frown", "brow_furrow", "brow_raise", "eyes_heavy", "looking_away", "looking_down", "head_tilt", "head_nod", "head_shake"]) { smooth(S, n, null, dt); cues[n] = null; }
    S.hold = {}; S.head = [];
  } else {
    for (const n of ["smile", "frown", "brow_furrow", "brow_raise", "eyes_heavy", "looking_away", "looking_down", "head_tilt", "head_nod", "head_shake"]) cues[n] = S.ema[n] !== undefined ? S.ema[n] : S.hold[n];
  }

  // ---- body cues
  const P = r.pose;
  let provisional = false, bodyM = null;
  const bodyNames = ["lean_in", "lean_back", "slump", "hand_to_face", "fidget"];
  if (P && ptOk(P[11]) && ptOk(P[12]) && ptOk(P[0])) {
    const w = Math.hypot(P[11][0] - P[12][0], P[11][1] - P[12][1]);
    const neck = ((P[11][1] + P[12][1]) / 2 - P[0][1]) / (w || 1);
    if (w > 0.02) {
      bodyM = { w: Math.round(w * 1e4) / 1e4, neck: Math.round(neck * 1e4) / 1e4 };
      S.shW.push([t, w]); S.neck.push([t, neck]);
      S.shW = S.shW.filter(e => t - e[0] <= 60); S.neck = S.neck.filter(e => t - e[0] <= 60);
      const own = CUES.baseline && CUES.baseline.shoulder ? { w: CUES.baseline.shoulder, n: CUES.baseline.neck } : null;
      let bw = own && own.w, bn = own && own.n;
      if (!own && t - S.born >= 5) { bw = median(S.shW.map(e => e[1])); bn = median(S.neck.map(e => e[1])); provisional = true; }
      if (bw) {
        cues.lean_in = smooth(S, "lean_in", clamp01((w / bw - 1) / 0.3), dt);
        cues.lean_back = smooth(S, "lean_back", clamp01((1 - w / bw) / 0.3), dt);
        cues.slump = smooth(S, "slump", clamp01((bn - neck) / (0.35 * Math.abs(bn || 1))), dt);
      } else for (const n of ["lean_in", "lean_back", "slump"]) cues[n] = null;
      const near = [15, 16].filter(i => ptOk(P[i])).map(i => Math.hypot(P[i][0] - P[0][0], P[i][1] - P[0][1]) / w);
      cues.hand_to_face = near.length ? holdUp(S, "hand_to_face", near[0] !== undefined && Math.min(...near) < 0.7 ? clamp01((0.9 - Math.min(...near)) / 0.5) : 0, dt) : null;
      // fidget: how far the shoulders, nose and wrists moved since last frame, in shoulder widths per second
      const pts = [0, 11, 12, 15, 16].map(i => (ptOk(P[i]) ? P[i] : null));
      if (S.prev) {
        const moves = [];
        for (let i = 0; i < pts.length; i++) if (pts[i] && S.prev[i]) moves.push(Math.hypot(pts[i][0] - S.prev[i][0], pts[i][1] - S.prev[i][1]) / w / dt);
        if (moves.length >= 3) S.fid = S.fid + (mean(moves) - S.fid) * (1 - Math.exp(-dt / 1.5));
        cues.fidget = scale(S.fid, CUE_SCALE.fidget);
      } else cues.fidget = 0;
      S.prev = pts;
    } else for (const n of bodyNames) cues[n] = null;
  } else { for (const n of bodyNames) { cues[n] = null; smooth(S, n, null, dt); } S.prev = null; }

  const rawOut = hasFace ? Object.fromEntries(Object.entries(S.raw).map(([k, v]) => [k, Math.round(v * 1e4) / 1e4])) : null;
  const snap = { t, present: S.present, provisional, calibrated: !!CUES.baseline, raw: rawOut, body: bodyM, cues: {}, blinkPerMin: Math.round(S.blinks.length * 60 / Math.max(10, Math.min(60, t - S.born)) * 10) / 10, faces: r.faces || 0 };
  for (const n of CUE_NAMES) {
    const v = cues[n] === undefined ? null : cues[n];
    snap.cues[n] = v === null ? null : { v: Math.round(v * 100) / 100, level: cuesLevel(v) };
  }
  S.hist.push(snap); S.hist = S.hist.filter(h => t - h.t <= CUE_KEEP);
  CUES.last = snap;
  for (const f of CUES.listeners) { try { f(snap); } catch { /* a listener must not stop the cues */ } }
  return snap;
}

function cuesSnapshot() { return CUES.last; }

// The last `ms` of history: mean and peak per cue, for the fusion step.
function cuesWindow(ms) {
  const S = CUES.S, out = {};
  if (!S.hist.length) return out;
  const from = S.t - ms / 1000;
  const rows = S.hist.filter(h => h.t >= from);
  for (const n of CUE_NAMES) {
    const vs = rows.map(h => h.cues[n]).filter(Boolean).map(c => c.v);
    if (!vs.length) { out[n] = null; continue; }
    const m = mean(vs), pk = Math.max(...vs);
    const event = n === "head_nod" || n === "head_shake" || n === "hand_to_face";
    out[n] = { mean: Math.round(m * 100) / 100, peak: Math.round(pk * 100) / 100, level: cuesLevel(event ? pk : m) };
  }
  return out;
}

// How many readings in the last `ms` had a face in view (so a window with no data says so).
function cuesCount(ms) {
  const S = CUES.S;
  if (!S.hist.length) return { frames: 0, face: 0 };
  const rows = S.hist.filter(h => h.t >= S.t - ms / 1000);
  return { frames: rows.length, face: rows.filter(h => h.present).length };
}

// Follow the detector.
if (typeof detOn === "function") {
  detOn((d) => {
    if (d.state !== "running") { if (CUES.S.t) cuesReset(); return; }
    if (d.last && d.last !== CUES.seen) { CUES.seen = d.last; cuesPush(d.last); }
  });
}
