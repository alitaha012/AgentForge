const VG = { on: false, loaded: false, lastOwnerAt: 0, windowMs: 8000 };

async function vgLoad() {
  try {
    const st = await (await api("/api/voice/id")).json();
    VG.on = !!(st && st.available && st.enrolled);
  } catch { VG.on = false; }
  VG.loaded = true;
  return VG.on;
}

function vgDecide(sp, now, strict) {
  if (!sp || sp.band === "off") return { accept: true, owner: false, why: "" };
  if (sp.band === "match") return { accept: true, owner: true, why: "" };
  if (sp.band === "short" && !strict && VG.lastOwnerAt
      && now - VG.lastOwnerAt <= VG.windowMs) {
    return { accept: true, owner: false, why: "short follow-up" };
  }
  return { accept: false, owner: false, why: sp.band === "short" ? "too short" : "other voice" };
}

function vgRefusal(out) {
  const sp = out && out.speaker;
  if (!sp || (sp.band !== "other" && sp.band !== "uncertain")) return "";
  return "That did not sound like you, so it was not typed.";
}

function vgNote(now) { VG.lastOwnerAt = now; }

async function vgChanged() {
  await vgLoad();
  if (typeof liveWakeWord !== "undefined" && liveWakeWord && !liveOn
      && typeof standbyStop === "function") {
    standbyStop();
    standbyStart();
  }
}
