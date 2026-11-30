// Camera awareness, step C1: consent, the on/off switch and the live indicator.
// The plan is in the project doc "camera-awareness-plan". Rules this file keeps:
//   - off by default, and off again after a reload (consent is per session);
//   - nothing opens the camera until the person agrees in our own dialog;
//   - while it is on, a visible pill says so and has a Stop button;
//   - stopping stops every track, so the browser releases the camera;
//   - the picture never leaves the browser (later steps send only cue text).
// Later steps (C2+) read the stream from CAM.stream.

const CAM = {
  state: "off",        // off | asking | on | error
  stream: null,
  error: "",
  agreed: false,       // consent given in this page session
  video: null,         // the <video> showing the stream (read by later steps)
  deviceId: "",        // the chosen camera, this page session only
  showPreview: true,
  status: "",          // what the detector is doing (set by cuesdetect.js)
  root: null, opener: null, pill: null, panel: null,
  listeners: [],
};

function camOn(fn) { CAM.listeners.push(fn); }
function camEmit() { for (const f of CAM.listeners) { try { f(CAM.state); } catch { /* a listener must not break the switch */ } } }

// One fixed corner holding the preview, the cue panel and the indicator, so they
// stack instead of covering each other.
function camDock() {
  let d = document.getElementById("cam-dock");
  if (!d) { d = document.createElement("div"); d.id = "cam-dock"; d.className = "cam-dock"; document.body.append(d); }
  return d;
}
function camDockTidy() {
  const d = document.getElementById("cam-dock");
  if (d && !d.children.length) d.remove();
}

function camH(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined) e.textContent = text;
  return e;
}

// Plain-language reasons, from the browser's own error names.
function camReason(err) {
  const n = (err && err.name) || "";
  if (n === "NotAllowedError" || n === "SecurityError")
    return "The browser did not allow the camera. Click the camera icon in the address bar, allow it, then try again.";
  if (n === "NotFoundError" || n === "OverconstrainedError")
    return "No camera was found. Plug one in or check that another app is not using it.";
  if (n === "NotReadableError" || n === "AbortError")
    return "The camera is busy or not responding. Close other apps that use it, then try again.";
  return "The camera could not be started" + (err && err.message ? ": " + err.message : ".");
}

async function camOpenStream(deviceId) {
  if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
    const e = new Error("This browser will not give the page a camera. On Chrome that usually means the page is not on localhost or https.");
    e.name = "NotSupported";
    throw e;
  }
  const video = { width: { ideal: 640 }, height: { ideal: 480 } };
  if (deviceId) video.deviceId = { exact: deviceId };
  else video.facingMode = { ideal: "user" };
  return navigator.mediaDevices.getUserMedia({ audio: false, video });
}

// The picture the later steps read. The preview is only mirrored with CSS, so
// the pixels (and left/right expressions) stay true to the person's own face.
function camAttach(stream) {
  const v = camH("video", "cam-video");
  v.muted = true; v.autoplay = true; v.setAttribute("playsinline", "");
  v.setAttribute("aria-label", "Your camera preview");
  v.srcObject = stream;
  CAM.video = v;
  const p = v.play && v.play(); if (p && p.catch) p.catch(() => {});
}

async function camDevices() {
  try {
    const all = await navigator.mediaDevices.enumerateDevices();
    return all.filter(d => d.kind === "videoinput");
  } catch { return []; }
}

// Switch cameras: the old one is released before the new one is asked for, so
// two cameras are never held at once.
async function camSwitch(deviceId) {
  if (CAM.state !== "on" || !deviceId || deviceId === CAM.deviceId) return;
  const prev = CAM.deviceId;
  camReleaseStream();
  CAM.state = "asking"; camRender(); camEmit();
  try {
    const stream = await camOpenStream(deviceId);
    if (CAM.state !== "asking") { stream.getTracks().forEach(t => t.stop()); return; }
    camHold(stream); CAM.deviceId = deviceId; CAM.state = "on";
  } catch (err) {
    CAM.state = "error"; CAM.error = camReason(err) + " Choose another camera or turn it on again.";
    CAM.deviceId = prev;
  }
  camRender(); camEmit();
}

function camHold(stream) {
  CAM.stream = stream;
  camAttach(stream);
  for (const t of stream.getVideoTracks()) {
    // Unplugged, or revoked from the address bar: switch off and say so.
    t.addEventListener("ended", () => { if (CAM.stream === stream) camStop("The camera stopped, so it is off."); });
  }
}

function camReleaseStream() {
  const s = CAM.stream;
  CAM.stream = null;
  if (CAM.video) { try { CAM.video.srcObject = null; } catch { /* gone */ } CAM.video = null; }
  if (s) for (const t of s.getTracks()) { try { t.stop(); } catch { /* already ended */ } }
}

// Start only after the person agreed in this page session.
async function camStart() {
  if (CAM.state === "on" || CAM.state === "asking") return CAM.state === "on";
  if (!CAM.agreed) return false;
  CAM.state = "asking"; CAM.error = ""; camRender(); camEmit();
  try {
    const stream = await camOpenStream();
    // Stopped while the browser prompt was open: release at once.
    if (CAM.state !== "asking") { stream.getTracks().forEach(t => t.stop()); return false; }
    camHold(stream);
    const st = stream.getVideoTracks()[0];
    CAM.deviceId = (st && st.getSettings && st.getSettings().deviceId) || CAM.deviceId;
    CAM.state = "on";
  } catch (err) {
    CAM.state = "error"; CAM.error = err && err.name === "NotSupported" ? err.message : camReason(err);
    CAM.stream = null;
  }
  camRender(); camEmit();
  return CAM.state === "on";
}

// Stop every track so the camera light and the browser indicator go out.
function camStop(note) {
  CAM.status = "";
  camReleaseStream();
  CAM.state = "off";
  CAM.error = note || "";
  camRender(); camEmit();
}

// Our own consent dialog comes first; the browser prompt only after "Turn on".
function camConsent(opener) {
  if (CAM.root) return;
  CAM.opener = opener || document.activeElement;
  const scrim = camH("div", "vid-scrim cam-scrim");
  const box = camH("div", "vid");
  box.setAttribute("role", "dialog"); box.setAttribute("aria-modal", "true");
  box.setAttribute("aria-labelledby", "cam-title"); box.tabIndex = -1;
  const head = camH("div", "vid-head");
  const h = camH("h2", "", "Let the agent see you?"); h.id = "cam-title";
  const x = camH("button", "vid-x ghost", "×"); x.type = "button"; x.setAttribute("aria-label", "Close");
  x.onclick = () => camCloseDialog();
  head.append(h, x);
  const lead = camH("p", "vid-lead",
    "While this is on, the agent can notice how you look as you talk, such as a frown, a nod, looking away, or leaning back, together with your voice. It uses that to answer more helpfully.");
  const facts = camH("ul", "cam-facts");
  for (const t of [
    "Your picture stays in this browser. Only a short text note about what was noticed is sent.",
    "Nothing is recorded or saved.",
    "It can be wrong. The agent treats it as a hint and may ask you instead of assuming.",
    "It only looks at you. Do not use it on employees or students.",
    "Turn it off any time with Stop. It is also off after you reload the page.",
  ]) facts.append(camH("li", "", t));
  const a = camH("div", "vid-actions");
  const yes = camH("button", "primary", "Turn on camera"); yes.type = "button";
  yes.onclick = async () => { CAM.agreed = true; camCloseDialog(true); await camStart(); };
  const no = camH("button", "ghost", "Not now"); no.type = "button"; no.onclick = () => camCloseDialog();
  a.append(yes, no);
  box.append(head, lead, facts, a);
  scrim.append(box);
  scrim.addEventListener("mousedown", e => { if (e.target === scrim) camCloseDialog(); });
  scrim.addEventListener("keydown", e => {
    if (e.key === "Escape") { e.stopPropagation(); camCloseDialog(); return; }
    if (e.key !== "Tab") return;
    const f = [...box.querySelectorAll("button:not([disabled])")];
    if (!f.length) return;
    const i = f.indexOf(document.activeElement);
    if (e.shiftKey && i <= 0) { e.preventDefault(); f[f.length - 1].focus(); }
    else if (!e.shiftKey && i === f.length - 1) { e.preventDefault(); f[0].focus(); }
  });
  document.body.append(scrim);
  CAM.root = scrim;
  if (typeof closePop === "function") closePop();
  yes.focus();
}

function camCloseDialog(keepFocus) {
  if (!CAM.root) return;
  CAM.root.remove(); CAM.root = null;
  if (!keepFocus && CAM.opener && CAM.opener.focus) CAM.opener.focus();
}

// The indicator pill: always visible while the camera is on or starting.
// The preview panel: the mirrored picture and, with more than one camera, a
// picker. Hiding the preview keeps the picture running off-screen (1 px, clear)
// so the later steps still get frames.
async function camPanel() {
  if (CAM.state !== "on" || !CAM.video) {
    if (CAM.panel) { CAM.panel.remove(); CAM.panel = null; camDockTidy(); }
    return;
  }
  let panel = CAM.panel;
  if (!panel) { panel = camH("div", "cam-panel"); CAM.panel = panel; camDock().append(panel); }
  panel.className = "cam-panel" + (CAM.showPreview ? "" : " cam-collapsed");
  if (CAM.video.parentNode !== panel) panel.prepend(CAM.video);
  const devs = await camDevices();
  if (CAM.panel !== panel || CAM.state !== "on") return;
  let row = panel.querySelector(".cam-pick");
  if (devs.length < 2) { if (row) row.remove(); return; }
  if (!row) { row = camH("label", "cam-pick"); panel.append(row); }
  row.replaceChildren(camH("span", "", "Camera"));
  const sel = camH("select", "");
  devs.forEach((d, i) => {
    const o = camH("option", "", d.label || "Camera " + (i + 1));
    o.value = d.deviceId; if (d.deviceId === CAM.deviceId) o.selected = true;
    sel.append(o);
  });
  sel.onchange = () => camSwitch(sel.value);
  row.append(sel);
}

function camRender() {
  let p = CAM.pill;
  const live = CAM.state === "on" || CAM.state === "asking";
  const msg = CAM.state === "error" || (CAM.state === "off" && CAM.error);
  camPanel();
  if (!live && !msg) { if (p) { p.remove(); CAM.pill = null; camDockTidy(); } camMenuLabel(); return; }
  if (!p) {
    p = camH("div", "cam-pill"); p.id = "cam-pill";
    p.setAttribute("role", "status"); p.setAttribute("aria-live", "polite");
    camDock().append(p); CAM.pill = p;
  }
  p.replaceChildren();
  p.dataset.state = CAM.state;
  if (live) {
    p.append(camH("span", "cam-dot"));
    p.append(camH("span", "cam-text", CAM.state === "asking" ? "Waiting for the camera…" : "Camera on · only notes are shared" + (CAM.status ? " · " + CAM.status : "")));
    if (CAM.state === "on") {
      const pv = camH("button", "cam-stop", CAM.showPreview ? "Hide preview" : "Show preview"); pv.type = "button";
      pv.setAttribute("aria-pressed", String(CAM.showPreview));
      pv.onclick = () => { CAM.showPreview = !CAM.showPreview; camRender(); };
      p.append(pv);
      if (typeof cuesPillButton === "function") p.append(cuesPillButton());
    }
    const stop = camH("button", "cam-stop", "Stop"); stop.type = "button"; stop.onclick = () => camStop();
    p.append(stop);
  } else {
    p.append(camH("span", "cam-text", CAM.error));
    const ok = camH("button", "cam-stop", "OK"); ok.type = "button";
    ok.onclick = () => { CAM.error = ""; if (CAM.state === "error") CAM.state = "off"; camRender(); };
    p.append(ok);
  }
  camMenuLabel();
}

function camMenuLabel() {
  const cb = document.getElementById("cam-btn");
  if (cb) cb.setAttribute("aria-pressed", String(CAM.state === "on" || CAM.state === "asking"));
  const b = document.getElementById("acct-camera");
  if (!b) return;
  const on = CAM.state === "on" || CAM.state === "asking";
  b.textContent = on ? "Camera on · turn off" : "Camera awareness…";
  b.setAttribute("aria-pressed", String(on));
}

function camToggle(opener) {
  if (CAM.state === "on" || CAM.state === "asking") { camStop(); return; }
  if (CAM.state === "error") { CAM.state = "off"; CAM.error = ""; }
  if (CAM.agreed) { camStart(); return; }
  camConsent(opener);
}

// Release the camera when the page goes away or the person signs out.
window.addEventListener("pagehide", () => { if (CAM.stream) camStop(); });

// A row in the account menu switches it.
(function camMount() {
  const anchor = document.getElementById("acct-voiceid") || document.getElementById("acct-add");
  if (!anchor || document.getElementById("acct-camera")) return;
  const b = camH("button", "row", "Camera awareness…");
  b.type = "button"; b.id = "acct-camera"; b.setAttribute("role", "menuitem");
  b.onclick = () => camToggle(document.getElementById("rail-acct"));
  anchor.after(b);
})();

// And a button beside the microphone, so it does not have to be found in a menu.
// It is tried again when the page has finished loading, in case the form was not
// there yet, and it follows the camera's state like the menu row does.
function camMountButton() {
  if (document.getElementById("cam-btn")) return true;
  const anchor = document.getElementById("mic") || document.getElementById("send");
  if (!anchor) return false;
  const b = document.createElement("button");
  b.type = "button"; b.id = "cam-btn"; b.className = "mic cam-btn";
  b.title = "Camera awareness (optional, off by default)";
  b.setAttribute("aria-label", "Camera awareness"); b.setAttribute("aria-pressed", "false");
  b.innerHTML = '<svg viewBox="0 0 24 24" width="17" height="17" aria-hidden="true"><path d="M4 7h10a2 2 0 0 1 2 2v6a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V9a2 2 0 0 1 2-2zm12 3.5 6-3v9l-6-3z" fill="currentColor"/></svg>';
  b.onclick = () => camToggle(b);
  anchor.before(b);
  camMenuLabel();
  return true;
}
camOn(() => {
  const b = document.getElementById("cam-btn");
  if (b) b.setAttribute("aria-pressed", String(CAM.state === "on" || CAM.state === "asking"));
});
if (!camMountButton()) window.addEventListener("load", camMountButton, { once: true });
