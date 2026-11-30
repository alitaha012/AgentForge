// Camera awareness C5: a short "neutral" calibration, so the cues are measured
// against how this person looks at rest, not against a global average.
//
// The person sits as they normally do and looks at the screen for 20 seconds.
// We keep the middle value (the median) of each face number and of the
// shoulder width and neck length, so a few odd frames cannot skew it. The
// result is only a handful of numbers, kept in memory for this page session:
// it is gone when the camera stops or the page reloads, like the camera itself.
// Nothing is stored or sent anywhere, and no picture is involved.

const CAL_SECONDS = 20;
const CAL_SETTLE = 2;           // first seconds ignored: the person is still getting comfortable
const CAL_MIN_FACE = 0.8;       // share of frames that must have a face
const CAL_MIN_FRAMES = 40;
const CAL_MIN_BODY = 0.5;       // share of frames that must show the shoulders for a body baseline
const CAL_KEYS = ["smile", "frown", "brow_furrow", "brow_raise", "gaze_side", "gaze_down", "yaw", "roll"];
// A resting value above this fraction of the "clearly" scale means the face was
// not at rest. Calibration exists to absorb how a face naturally looks, so the
// limits are high: only a clear smile, frown or grimace is refused. Some faces
// read as a little furrowed or smiling when perfectly neutral.
const CAL_REST = { smile: 0.75, frown: 0.75, brow_furrow: 0.9, brow_raise: 0.9 };
const CAL_REST_WORDS = { smile: "smiling", frown: "frowning", brow_furrow: "frowning with your eyebrows", brow_raise: "raising your eyebrows" };

const CAL = { state: "idle", t0: 0, t: 0, rows: [], frames: 0, faceFrames: 0, multi: 0, message: "", listeners: [] };

function calOn(fn) { CAL.listeners.push(fn); }
function calEmit() { for (const f of CAL.listeners) { try { f(calStatus()); } catch { /* a listener must not stop calibration */ } } }

function calStatus() {
  const left = CAL.state === "running" ? Math.max(0, Math.ceil(CAL_SECONDS - (CAL.t - CAL.t0))) : 0;
  return { state: CAL.state, secondsLeft: left, message: CAL.message, calibrated: !!(CUES.baseline && CUES.baseline.raw) };
}

function calMedian(a) { const s = [...a].sort((x, y) => x - y); const n = s.length; return n ? (n % 2 ? s[(n - 1) / 2] : (s[n / 2 - 1] + s[n / 2]) / 2) : 0; }
const calRound = (x) => Math.round(x * 1e4) / 1e4;

function calStart() {
  if (typeof CAM === "undefined" || CAM.state !== "on") { CAL.state = "failed"; CAL.message = "Turn the camera on first."; calEmit(); return false; }
  CAL.state = "running"; CAL.t0 = 0; CAL.t = 0; CAL.rows = []; CAL.frames = 0; CAL.faceFrames = 0; CAL.multi = 0;
  CAL.message = "Sit as you normally do, look at the screen and relax your face.";
  calEmit();
  return true;
}

function calCancel(note) {
  if (CAL.state === "running") { CAL.state = "idle"; CAL.message = note || ""; calEmit(); }
}

// The baseline from the collected frames, or { error } saying what to fix.
function calBuild(rows, frames, faceFrames, multi) {
  if (frames < CAL_MIN_FRAMES) return { error: "Too few pictures were read. Close other heavy tabs and try again." };
  if (faceFrames / frames < CAL_MIN_FACE) return { error: "Your face was not in view for enough of the time. Face the camera and try again." };
  if (multi / frames > 0.2) return { error: "More than one face was in view. Only you should be in front of the camera." };
  const raw = {};
  for (const k of CAL_KEYS) raw[k] = calRound(calMedian(rows.map(r => r.raw[k] || 0)));
  for (const k of Object.keys(CAL_REST)) {
    if (raw[k] > CAL_REST[k] * CUE_SCALE[k][1]) return { error: "You were " + CAL_REST_WORDS[k] + " during calibration. Rest your face and try again." };
  }
  const b = { raw, at: Date.now() };
  const body = rows.filter(r => r.body);
  if (body.length / frames >= CAL_MIN_BODY) { b.shoulder = calRound(calMedian(body.map(r => r.body.w))); b.neck = calRound(calMedian(body.map(r => r.body.neck))); }
  return { baseline: b };
}

function calFinish() {
  const out = calBuild(CAL.rows, CAL.frames, CAL.faceFrames, CAL.multi);
  CAL.rows = [];
  if (out.error) { CAL.state = "failed"; CAL.message = out.error; }
  else {
    cuesSetBaseline(out.baseline);
    CAL.state = "done";
    CAL.message = out.baseline.shoulder ? "Done. Face and posture now compare with your own rest." : "Done for your face. Your shoulders were not in view, so posture still compares with the last minute.";
  }
  calEmit();
}

function calClear() { cuesSetBaseline(null); CAL.state = "idle"; CAL.message = ""; calEmit(); }

function calFrame(snap) {
  if (CAL.state !== "running") return;
  if (!CAL.t0) CAL.t0 = snap.t;
  CAL.t = snap.t;
  const el = snap.t - CAL.t0;
  if (el >= CAL_SETTLE) {
    CAL.frames++;
    if (snap.raw) { CAL.faceFrames++; CAL.rows.push({ raw: snap.raw, body: snap.body }); }
    if (snap.faces > 1) CAL.multi++;
  }
  if (el >= CAL_SECONDS) calFinish(); else calEmit();
}

if (typeof cuesOn === "function") cuesOn(calFrame);
// the baseline belongs to this camera session
if (typeof camOn === "function") camOn(() => {
  if (typeof CAM !== "undefined" && CAM.state !== "on") { if (CAL.state === "running") calCancel("The camera stopped."); if (CUES.baseline) calClear(); }
});
