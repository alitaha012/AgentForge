
const AWARE = { turn: null, last: null, ttlMs: 180000, listeners: [] };

function awareOn(fn) { AWARE.listeners.push(fn); }
function awareEmit() { for (const f of AWARE.listeners) { try { f(AWARE.last); } catch { } } }

const AWARE_SEND = /^\/api\/(chat|teams\/[^/]+\/run)$/;

function awareBadge(line) {
  if (typeof document === "undefined") return;
  const mine = document.querySelectorAll("#chat .msg.me");
  const last = mine[mine.length - 1];
  if (!last || last.querySelector(".aware-badge")) return;
  const b = document.createElement("div");
  b.className = "aware-badge";
  b.textContent = "camera and voice hints sent";
  b.title = line || "";
  last.appendChild(b);
}

function awareActive() {
  return typeof CAM !== "undefined" && CAM.state === "on" && typeof DET !== "undefined" && DET.state === "running";
}

function awarePacket(fused) {
  if (!fused || fused.empty) return null;
  return {
    camera: fused.items.filter(i => i.src === "camera").map(i => ({ key: i.key, level: i.level })),
    voice: fused.items.filter(i => i.src === "voice").map(i => ({ key: i.key, dir: i.dir, level: i.level })),
    mixed: fused.mixedPairs || [],
  };
}

function awareBefore(path, opts) {
  const method = (opts && opts.method) || "GET";
  if (method !== "POST") return null;
  if (path === "/api/voice" && opts.body && typeof FormData !== "undefined" && opts.body instanceof FormData) {
    if (!awareActive()) { AWARE.turn = null; return null; }
    opts.body.append("prosody", "1");
    const seen = typeof guardUsable !== "function" || guardUsable();
    const w = seen && typeof cuesWindow === "function" ? cuesWindow(FUSE_WINDOW_MS) : null;
    const frames = seen && typeof cuesCount === "function" ? cuesCount(FUSE_WINDOW_MS) : null;
    AWARE.turn = { at: Date.now(), win: w, frames, calibrated: !!(typeof CUES !== "undefined" && CUES.baseline && CUES.baseline.raw), prosody: null, pending: true };
    return null;
  }
  if (AWARE_SEND.test(path) && typeof opts.body === "string") {
    const t = AWARE.turn;
    if (!t || t.pending || Date.now() - t.at > AWARE.ttlMs || !awareActive()) return null;
    AWARE.turn = null;
    const fused = fuse({ win: t.win, frames: t.frames, prosody: t.prosody, calibrated: t.calibrated });
    const packet = awarePacket(fused);
    if (!packet) { AWARE.last = null; awareEmit(); return null; }
    let body; try { body = JSON.parse(opts.body); } catch { return null; }
    body.awareness = packet;
    AWARE.last = { at: Date.now(), line: fused.line, packet };
    awareBadge(fused.line);
    awareEmit();
    return { ...opts, body: JSON.stringify(body) };
  }
  return null;
}

function awareAfter(path, opts, r) {
  if (path !== "/api/voice" || !AWARE.turn || !AWARE.turn.pending) return;
  const t = AWARE.turn;
  r.clone().json().then(out => {
    if (AWARE.turn !== t) return;
    t.pending = false;
    if (!out || !out.text) { AWARE.turn = null; return; }
    t.prosody = out.prosody || null;
  }).catch(() => { if (AWARE.turn === t) AWARE.turn = null; });
}

if (typeof API_HOOKS !== "undefined") { API_HOOKS.before.push(awareBefore); API_HOOKS.after.push(awareAfter); }
if (typeof camOn === "function") camOn(() => { if (typeof CAM !== "undefined" && CAM.state !== "on") { AWARE.turn = null; } });
