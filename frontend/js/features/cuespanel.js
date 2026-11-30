// Camera awareness C4: a small live panel that shows every cue as it is read,
// so the cut-off numbers can be checked against a real face. Off by default;
// the pill has a "Show cues" button while the camera is on. Shows words and
// bars only. No picture, no history, nothing is sent anywhere.

const CUEP = { open: false, el: null, rows: {}, head: null, fuse: null, fuseAt: -9 };

const CUE_LABELS = {
  smile: "Smile", frown: "Mouth turned down", brow_furrow: "Brows drawn together", brow_raise: "Brows raised",
  eyes_heavy: "Eyes heavy or closing", looking_away: "Looking away", looking_down: "Looking down", head_tilt: "Head tilted",
  head_nod: "Nodding", head_shake: "Shaking head", lean_in: "Leaning in", lean_back: "Leaning back",
  slump: "Slumped", hand_to_face: "Hand near face", fidget: "Fidgeting",
};

function cuesPillButton() {
  const b = document.createElement("button");
  b.type = "button"; b.className = "cam-stop";
  b.textContent = CUEP.open ? "Hide cues" : "Show cues";
  b.setAttribute("aria-pressed", String(CUEP.open));
  b.onclick = () => { CUEP.open = !CUEP.open; cuesPanelRender(); if (typeof camRender === "function") camRender(); };
  return b;
}

function cuesPanelRender() {
  const on = CUEP.open && typeof CAM !== "undefined" && CAM.state === "on";
  if (!on) { if (CUEP.el) { CUEP.el.remove(); CUEP.el = null; CUEP.rows = {}; if (typeof camDockTidy === "function") camDockTidy(); } return; }
  if (CUEP.el) return;
  const el = document.createElement("div");
  el.className = "cam-cues"; el.setAttribute("role", "group"); el.setAttribute("aria-label", "Live camera cues");
  const head = document.createElement("p"); head.className = "cam-cues-head"; head.textContent = "Looking for a face…";
  const note = document.createElement("p"); note.className = "cam-cues-note";
  note.textContent = "Test view. These numbers are first estimates and are only a hint about what the body is doing.";
  const cal = document.createElement("div"); cal.className = "cam-cal";
  const calText = document.createElement("p"); calText.className = "cam-cal-text"; calText.setAttribute("role", "status");
  const calBtn = document.createElement("button"); calBtn.type = "button"; calBtn.className = "cam-stop";
  const calReset = document.createElement("button"); calReset.type = "button"; calReset.className = "cam-stop"; calReset.textContent = "Reset";
  calBtn.onclick = () => { const s = typeof calStatus === "function" ? calStatus() : null; if (s && s.state === "running") calCancel("Stopped."); else if (typeof calStart === "function") calStart(); };
  calReset.onclick = () => { if (typeof calClear === "function") calClear(); };
  cal.append(calText, calBtn, calReset);
  el.append(head, note, cal);
  CUEP.cal = { text: calText, btn: calBtn, reset: calReset };
  for (const n of CUE_NAMES) {
    const row = document.createElement("div"); row.className = "cam-cue";
    const name = document.createElement("span"); name.className = "cam-cue-name"; name.textContent = CUE_LABELS[n] || n;
    const bar = document.createElement("span"); bar.className = "cam-cue-bar"; bar.setAttribute("aria-hidden", "true");
    const fill = document.createElement("span"); bar.append(fill);
    const lvl = document.createElement("span"); lvl.className = "cam-cue-level"; lvl.textContent = "–";
    row.append(name, bar, lvl); el.append(row);
    CUEP.rows[n] = { row, fill, lvl };
  }
  const fuse = document.createElement("p"); fuse.className = "cam-fuse"; fuse.setAttribute("aria-live", "off");
  el.append(fuse); CUEP.fuse = fuse; CUEP.fuseAt = -9;
  (typeof camDock === "function" ? camDock() : document.body).append(el);
  CUEP.el = el; CUEP.head = head;
  cuesCalUpdate(typeof calStatus === "function" ? calStatus() : null);
  if (typeof cuesSnapshot === "function" && cuesSnapshot()) cuesPanelUpdate(cuesSnapshot());
}

// What the agent would be told right now, refreshed about once a second. Test view only.
function cuesFuseUpdate(snap) {
  if (!CUEP.fuse || typeof fuseNow !== "function" || snap.t - CUEP.fuseAt < 1) return;
  CUEP.fuseAt = snap.t;
  const f = fuseNow(null);
  CUEP.fuse.textContent = f.empty ? "Would tell the agent: nothing worth saying." : "Would tell the agent: " + f.line;
}

function cuesPanelUpdate(snap) {
  if (!CUEP.el) return;
  cuesFuseUpdate(snap);
  CUEP.head.textContent = !snap.present ? "No face in view"
    : "Face found" + (snap.calibrated ? " · compared with your own rest" : "") + (snap.provisional && !snap.calibrated ? " · body cues compared with the last minute" : "") + " · blinks " + snap.blinkPerMin + "/min";
  for (const n of CUE_NAMES) {
    const r = CUEP.rows[n], c = snap.cues[n];
    r.fill.style.setProperty("--lv", c ? String(c.v) : "0");
    r.lvl.textContent = c ? c.level : "–";
    r.row.dataset.level = c ? c.level : "unknown";
  }
}

function cuesCalUpdate(st) {
  if (!CUEP.el || !CUEP.cal || !st) return;
  const c = CUEP.cal;
  c.text.textContent = st.state === "running" ? "Calibrating… " + st.secondsLeft + " s left. " + st.message
    : st.message || (st.calibrated ? "Calibrated to you." : "Not calibrated. Cues compare with an average face.");
  c.btn.textContent = st.state === "running" ? "Cancel calibration" : st.calibrated ? "Calibrate again" : "Calibrate (20 s)";
  c.reset.hidden = !st.calibrated || st.state === "running";
  CUEP.el.dataset.cal = st.state;
}

if (typeof cuesOn === "function") cuesOn(cuesPanelUpdate);
if (typeof calOn === "function") calOn(cuesCalUpdate);
if (typeof camOn === "function") camOn(() => cuesPanelRender());
