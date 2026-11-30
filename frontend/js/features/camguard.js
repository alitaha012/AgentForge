const GUARD = {
  dark: false, muted: false, lowBattery: false, luma: null,
  darkBelow: 0.10, brightAbove: 0.14, darkNeed: 3, brightNeed: 2,
  low: 0, high: 0, everyMs: 1000, timer: null, canvas: null, lowLevel: 0.2,
  listeners: [],
};

function guardOn(fn) { GUARD.listeners.push(fn); }
function guardEmit() { for (const f of GUARD.listeners) { try { f(GUARD); } catch { } } }

function guardLuma(data) {
  let sum = 0, n = 0;
  for (let i = 0; i + 2 < data.length; i += 4) {
    sum += (0.2126 * data[i] + 0.7152 * data[i + 1] + 0.0722 * data[i + 2]) / 255;
    n++;
  }
  return n ? sum / n : null;
}

function guardStep(luma) {
  if (luma === null || luma === undefined) return;
  GUARD.luma = luma;
  const was = GUARD.dark;
  if (luma < GUARD.darkBelow) { GUARD.low++; GUARD.high = 0; }
  else if (luma >= GUARD.brightAbove) { GUARD.high++; GUARD.low = 0; }
  else { GUARD.low = 0; GUARD.high = 0; }
  if (!GUARD.dark && GUARD.low >= GUARD.darkNeed) GUARD.dark = true;
  if (GUARD.dark && GUARD.high >= GUARD.brightNeed) GUARD.dark = false;
  if (GUARD.dark !== was) guardEmit();
}

function guardMute(on) {
  if (GUARD.muted === !!on) return;
  GUARD.muted = !!on;
  guardEmit();
}

function guardBattery(level, charging) {
  const low = !charging && level < GUARD.lowLevel;
  if (low === GUARD.lowBattery) return;
  GUARD.lowBattery = low;
  if (typeof DET !== "undefined") DET.targetFps = low ? 4 : 8;
  guardEmit();
}

function guardUsable() { return !GUARD.dark && !GUARD.muted; }

function guardShort() {
  if (GUARD.muted) return "paused: camera blocked";
  if (GUARD.dark) return "paused: too dark";
  return "";
}

function guardNote() {
  if (GUARD.muted) return "The camera looks blocked or covered, so camera hints are paused.";
  if (GUARD.dark) return "It is too dark to read your face, so camera hints are paused. Turn on a light.";
  return "";
}

function guardSample() {
  const v = typeof CAM !== "undefined" ? CAM.video : null;
  if (!v || v.readyState < 2 || !v.videoWidth || typeof document === "undefined") return;
  if (!GUARD.canvas) { GUARD.canvas = document.createElement("canvas"); GUARD.canvas.width = 16; GUARD.canvas.height = 12; }
  try {
    const c = GUARD.canvas.getContext("2d", { willReadFrequently: true });
    c.drawImage(v, 0, 0, 16, 12);
    guardStep(guardLuma(c.getImageData(0, 0, 16, 12).data));
  } catch { }
}

function guardStart() {
  if (GUARD.timer) return;
  GUARD.timer = setInterval(guardSample, GUARD.everyMs);
}

function guardReset() {
  if (GUARD.timer) { clearInterval(GUARD.timer); GUARD.timer = null; }
  const changed = GUARD.dark || GUARD.muted;
  GUARD.dark = false; GUARD.muted = false; GUARD.low = 0; GUARD.high = 0; GUARD.luma = null;
  if (changed) guardEmit();
}

if (typeof camOn === "function") {
  camOn((state) => { if (state === "on") guardStart(); else guardReset(); });
}

if (typeof navigator !== "undefined" && typeof navigator.getBattery === "function") {
  navigator.getBattery().then((b) => {
    const upd = () => guardBattery(b.level, b.charging);
    b.addEventListener("levelchange", upd);
    b.addEventListener("chargingchange", upd);
    upd();
  }).catch(() => { });
}
