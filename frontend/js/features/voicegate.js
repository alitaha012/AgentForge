// Owner-only listening. When a voice is enrolled, the server checks every
// spoken clip (see backend/features/voice/gate.py) and this file decides what
// to do with the answer. Only the signed-in user's voice is read.
const VG = { on: false, loaded: false, lastOwnerAt: 0, windowMs: 8000 };

async function vgLoad() {
  try {
    const st = await (await api("/api/voice/id")).json();
    VG.on = !!(st && st.available && st.enrolled);
  } catch { VG.on = false; }
  VG.loaded = true;
  return VG.on;
}

// sp: the server's speaker verdict ({band, score, threshold}) or null.
// strict: waking from standby needs a clear match; a short clip never wakes.
function vgDecide(sp, now, strict) {
  if (!sp || sp.band === "off") return { accept: true, owner: false, why: "" };
  if (sp.band === "match") return { accept: true, owner: true, why: "" };
  if (sp.band === "short" && !strict && VG.lastOwnerAt
      && now - VG.lastOwnerAt <= VG.windowMs) {
    return { accept: true, owner: false, why: "short follow-up" };
  }
  return { accept: false, owner: false, why: sp.band === "short" ? "too short" : "other voice" };
}

// Button-press voice input (builder and teams): a deliberate press accepts a
// short clip, but another person's voice is refused. Returns a message or "".
function vgRefusal(out) {
  const sp = out && out.speaker;
  if (!sp || (sp.band !== "other" && sp.band !== "uncertain")) return "";
  return "That did not sound like you, so it was not typed.";
}

function vgNote(now) { VG.lastOwnerAt = now; }

// Called after the Voice ID dialog saves or deletes a voice.
async function vgChanged() {
  await vgLoad();
  if (typeof liveWakeWord !== "undefined" && liveWakeWord && !liveOn
      && typeof standbyStop === "function") {
    standbyStop();
    standbyStart();
  }
}
