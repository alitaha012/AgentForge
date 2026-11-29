// Voice ID: teach the builder your voice so it answers only you.
// A dialog opened from the account menu: record ten short phrases, test it,
// pick how strict it is, or delete it. Only the server-side voiceprint (numbers)
// is kept, never the recordings. The engine and thresholds are in
// backend/features/voice/speaker.py; the plan is docs/VOICE-ID-PLAN.md.

// Ten phrases, each asked a little differently (closer, softer, faster, as a
// question) so the voiceprint covers how you really sound, not one read-out.
// The wake word is spoken inside a sentence because a clip needs 1.2 s.
function vidWake() {
  const w = (typeof liveWakePhrase !== "undefined" && liveWakePhrase) || "let start build";
  return w[0].toUpperCase() + w.slice(1);
}
const VID_PHRASES = [
  "Hey builder, open the dashboard and show me the running tasks.",
  "Please ask the team to prepare a short plan for tomorrow.",
  "I would like a summary of the latest report, please.",
  "Can you check what is still waiting for my approval?",
  "Stop there for now, and thanks for your help today.",
  () => vidWake() + ", and make a new team for me.",
  "Show me what the team finished this morning.",
  "What is the status of the research task?",
  "Add a writer to the team, and keep the reply short.",
  "Thank you, that is all I needed for now.",
];
const VID_TIPS = [
  "Your normal voice, about an arm's length from the microphone.",
  "Your normal voice.",
  "A little quieter, as if it were late in the evening.",
  "Say it as a question.",
  "Your normal voice.",
  "This is your wake word. Say it the way you will say it for real.",
  "A little faster.",
  "Lean back a little, so you are farther from the microphone.",
  "Move a little closer to the microphone.",
  "Relaxed, as if you were tired.",
];
function vidPhrase(i) { const p = VID_PHRASES[i]; return typeof p === "function" ? p() : p; }
const VID_MAX_MS = 9000;
const VID_LEVEL_HELP = {
  strict: "Fewer mistakes about who is speaking. You may need to repeat yourself in a noisy room.",
  normal: "A good balance for most rooms.",
  relaxed: "Easier to be heard in noise. A similar-sounding voice might get through.",
};

const VID = { st: null, step: 0, root: null, opener: null, rec: null, busy: false, mode: "enroll", confirm: false, note: "", result: null, scores: [], recent: [] };

function vidH(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined) e.textContent = text;
  return e;
}

function vidBtn(label, cls, onclick, disabled) {
  const b = vidH("button", cls, label);
  b.type = "button"; b.onclick = onclick; if (disabled) b.disabled = true;
  return b;
}

// ---- recording -------------------------------------------------------------
async function vidRecordStart(onLevel) {
  if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia || typeof MediaRecorder === "undefined") {
    throw new Error("This browser cannot record audio here. Use a recent Chrome, Edge, Firefox or Safari over https or localhost.");
  }
  let stream;
  try { stream = await navigator.mediaDevices.getUserMedia({ audio: true }); }
  catch (e) {
    throw new Error(e && e.name === "NotFoundError"
      ? "No microphone was found."
      : "The microphone is blocked. Allow it in the address bar, then try again.");
  }
  const rec = new MediaRecorder(stream), chunks = [];
  rec.ondataavailable = e => { if (e.data && e.data.size) chunks.push(e.data); };
  let ctx = null, raf = 0, timer = 0, cancelled = false;
  try {
    const AC = window.AudioContext || window.webkitAudioContext;
    if (AC && onLevel) {
      ctx = new AC();
      const an = ctx.createAnalyser(); an.fftSize = 512;
      ctx.createMediaStreamSource(stream).connect(an);
      const buf = new Uint8Array(an.fftSize);
      const tick = () => {
        an.getByteTimeDomainData(buf);
        let peak = 0; for (const v of buf) peak = Math.max(peak, Math.abs(v - 128));
        onLevel(Math.min(1, peak / 90));
        raf = requestAnimationFrame(tick);
      };
      tick();
    }
  } catch { /* the meter is a nicety */ }
  const started = Date.now();
  const done = new Promise(resolve => {
    rec.onstop = () => {
      cancelAnimationFrame(raf); clearTimeout(timer);
      stream.getTracks().forEach(t => t.stop());
      if (ctx && ctx.close) ctx.close().catch(() => {});
      if (onLevel) onLevel(0);
      resolve(cancelled ? null : { blob: new Blob(chunks, { type: rec.mimeType || "audio/webm" }), secs: (Date.now() - started) / 1000 });
    };
  });
  rec.start();
  timer = setTimeout(() => { if (rec.state !== "inactive") rec.stop(); }, VID_MAX_MS);
  return {
    stop: () => { if (rec.state !== "inactive") rec.stop(); },
    cancel: () => { cancelled = true; if (rec.state !== "inactive") rec.stop(); },
    done,
  };
}

// ---- the dialog ------------------------------------------------------------
async function vidOpen(opener) {
  if (VID.root) return;
  VID.opener = opener || document.activeElement;
  VID.step = 0; VID.mode = "enroll"; VID.confirm = false; VID.note = ""; VID.result = null; VID.scores = []; VID.recent = [];
  const scrim = vidH("div", "vid-scrim");
  const box = vidH("div", "vid");
  box.setAttribute("role", "dialog"); box.setAttribute("aria-modal", "true");
  box.setAttribute("aria-labelledby", "vid-title"); box.tabIndex = -1;
  scrim.append(box);
  scrim.addEventListener("mousedown", e => { if (e.target === scrim) vidClose(); });
  scrim.addEventListener("keydown", vidKeys);
  document.body.append(scrim);
  VID.root = scrim; VID.box = box;
  if (typeof closePop === "function") closePop();
  vidRender();
  box.focus();
  try { VID.st = await (await api("/api/voice/id")).json(); }
  catch (e) { VID.note = e.message; }
  if (VID.st && VID.st.enrolled) { VID.mode = "ready"; await vidLoadRecent(); }
  vidRender();
}

function vidClose() {
  if (!VID.root) return;
  if (VID.rec) { VID.rec.cancel(); VID.rec = null; }
  VID.root.remove(); VID.root = null; VID.box = null;
  if (typeof vgChanged === "function") vgChanged();
  if (VID.opener && VID.opener.focus) VID.opener.focus();
}

function vidKeys(e) {
  if (e.key === "Escape") { e.stopPropagation(); vidClose(); return; }
  if (e.key !== "Tab") return;
  const f = [...VID.box.querySelectorAll("button:not([disabled])")];
  if (!f.length) { e.preventDefault(); return; }
  const first = f[0], last = f[f.length - 1], a = document.activeElement;
  if (e.shiftKey && (a === first || a === VID.box)) { e.preventDefault(); last.focus(); }
  else if (!e.shiftKey && a === last) { e.preventDefault(); first.focus(); }
}

function vidRender() {
  const box = VID.box; if (!box) return;
  const keep = document.activeElement && document.activeElement.dataset ? document.activeElement.dataset.keep : "";
  box.textContent = "";
  const head = vidH("div", "vid-head");
  const title = vidH("h2", "", "Voice ID"); title.id = "vid-title";
  const x = vidBtn("×", "vid-x ghost", vidClose); x.setAttribute("aria-label", "Close Voice ID");
  head.append(title, x);
  box.append(head);
  box.append(vidH("p", "vid-lead", "Teach the builder your voice. After you say the trigger word it answers only you and ignores other voices."));

  const st = VID.st;
  if (!st) { box.append(vidH("p", "vid-note", VID.note || "Loading…")); vidFoot(box); return; }
  if (!st.available) {
    box.append(vidH("p", "vid-note vid-warn", "Voice ID is not installed on this server."));
    box.append(vidH("pre", "vid-code", st.install));
    vidFoot(box); return;
  }
  if (VID.mode === "ready" && st.enrolled) vidReady(box, st); else vidEnroll(box, st);
  const live = vidH("p", "vid-status", VID.note);
  live.setAttribute("role", "status"); live.setAttribute("aria-live", "polite");
  box.append(live);
  vidFoot(box);
  if (keep) { const k = box.querySelector(`[data-keep="${keep}"]`); if (k) k.focus(); }
}

function vidFoot(box) {
  box.append(vidH("p", "vid-fine", "Only a numeric voiceprint is kept on this server, never your recordings. Voice ID is a convenience, not a lock: approvals and deletions still need a click."));
}

function vidMeter() {
  const m = vidH("div", "vid-meter"); m.setAttribute("aria-hidden", "true");
  m.append(vidH("span"));
  return m;
}

function vidSetLevel(v) {
  const s = VID.box && VID.box.querySelector(".vid-meter span");
  if (s) s.style.setProperty("--lv", v.toFixed(2));
}

function vidRecordRow(label, onDone) {
  const row = vidH("div", "vid-rec");
  const meter = vidMeter();
  const b = vidBtn(VID.rec ? "Stop" : label, "primary", () => vidToggle(onDone), VID.busy);
  b.dataset.keep = "rec";
  if (VID.rec) b.classList.add("recording");
  row.append(b, meter);
  return row;
}

async function vidToggle(onDone) {
  if (VID.rec) { VID.rec.stop(); return; }
  VID.note = "";
  try { VID.rec = await vidRecordStart(vidSetLevel); }
  catch (e) { VID.note = e.message; vidRender(); return; }
  VID.note = "Listening… tap Stop when you finish.";
  vidRender();
  const clip = await VID.rec.done;
  VID.rec = null;
  if (!clip || !VID.root) return;
  VID.busy = true; VID.note = VID.st && !VID.st.model_ready ? "Getting ready (a one-time download of the voice model)…" : "Checking…";
  vidRender();
  try { await onDone(clip.blob); }
  catch (e) { VID.note = e.message; }
  VID.busy = false;
  vidRender();
}

function vidForm(blob) {
  const f = new FormData();
  f.append("clip", blob, "clip.webm");
  return f;
}

function vidEnroll(box, st) {
  const n = VID_PHRASES.length, step = Math.min(VID.step, n - 1);
  const have = st.samples || 0;
  const dots = vidH("ol", "vid-dots");
  VID_PHRASES.forEach((_, i) => {
    const li = vidH("li", i < have ? "done" : (i === step ? "now" : ""));
    li.setAttribute("aria-label", `Phrase ${i + 1} of ${n}${i < have ? ", saved" : ""}`);
    dots.append(li);
  });
  box.append(vidH("p", "vid-step", `Phrase ${step + 1} of ${n}. Read it aloud.`), dots);
  box.append(vidH("blockquote", "vid-phrase", vidPhrase(step)), vidH("p", "vid-hint", VID_TIPS[step] || ""));
  box.append(vidRecordRow("Record", async (blob) => {
    const r = await (await api("/api/voice/id/enroll", { method: "POST", body: vidForm(blob) })).json();
    VID.st = r;
    if (!r.ok) { VID.note = r.reason; return; }
    VID.note = "Saved.";
    VID.step = (VID.step + 1) % n;
    if (r.samples >= r.target) { VID.mode = "ready"; VID.note = "Your voice is saved. Try it below."; }
  }));
  if (have >= (st.needed || 6)) {
    const a = vidH("div", "vid-actions");
    a.append(vidBtn("Done for now", "ghost", () => { VID.mode = "ready"; VID.note = ""; vidRender(); }));
    box.append(a);
  } else {
    box.append(vidH("p", "vid-hint", `Record at least ${st.needed || 6} phrases. Ten works best, because it learns how you sound in different moods and distances.`));
  }
}

// Suggest the strictest level your own voice clears with a safe margin.
function vidAdvise(scores, levels) {
  const own = scores.filter(x => x >= 0.3);
  if (own.length < 3) return { ready: false, need: 3 - own.length };
  const min = Math.min(...own);
  for (const l of ["strict", "normal", "relaxed"]) {
    if (levels && levels[l] != null && levels[l] <= min - 0.05) return { ready: true, level: l, min };
  }
  return { ready: true, level: null, min };
}

function vidAgo(at) {
  const s = Math.max(0, Math.round(Date.now() / 1000 - at));
  return s < 90 ? s + " s ago" : Math.round(s / 60) + " min ago";
}

async function vidLoadRecent() {
  try { VID.recent = (await (await api("/api/voice/id/recent")).json()).checks || []; }
  catch { VID.recent = []; }
}

function vidReady(box, st) {
  box.append(vidH("p", "vid-ok", `Your voice is saved (${st.samples} sample${st.samples === 1 ? "" : "s"}).`));
  const t = vidH("div", "vid-block");
  t.append(vidH("h3", "", "Test it"));
  t.append(vidH("p", "vid-hint", "Say any sentence. This shows whether it would answer you."));
  t.append(vidRecordRow("Test my voice", async (blob) => {
    const r = await (await api("/api/voice/id/verify", { method: "POST", body: vidForm(blob) })).json();
    VID.result = r; VID.note = "";
    if (r.band !== "short" && r.score > 0) VID.scores.push(r.score);
    await vidLoadRecent();
  }));
  if (VID.result) {
    const r = VID.result;
    const words = { match: "That sounded like you. It would answer.", uncertain: "Not sure it was you. It would stay quiet. Move closer to the microphone and try again.",
      other: r.reason || "That did not match your voice. It would stay quiet.", short: "Too short to tell. Say a full sentence." };
    const p = vidH("p", "vid-result " + r.band, words[r.band] || "");
    t.append(p);
    if (r.threshold) t.append(vidH("p", "vid-fine", `Match score ${r.score} (needs ${r.threshold}).`));
  }
  box.append(t);

  const s = vidH("div", "vid-block");
  s.append(vidH("h3", "", "How strict"));
  const seg = vidH("div", "seg vid-seg"); seg.setAttribute("role", "group"); seg.setAttribute("aria-label", "How strict");
  ["strict", "normal", "relaxed"].forEach(l => {
    const b = vidBtn(l[0].toUpperCase() + l.slice(1), "", async () => {
      try { VID.st = await (await api("/api/voice/id/strictness", { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ level: l }) })).json(); VID.note = ""; }
      catch (e) { VID.note = e.message; }
      vidRender();
    });
    b.dataset.level = l; b.dataset.keep = "lv-" + l;
    b.setAttribute("aria-pressed", String(st.strictness === l));
    seg.append(b);
  });
  s.append(seg, vidH("p", "vid-hint", VID_LEVEL_HELP[st.strictness] || ""));
  const adv = vidAdvise(VID.scores, st.levels);
  if (!adv.ready) {
    s.append(vidH("p", "vid-hint", `Test it ${adv.need} more time${adv.need === 1 ? "" : "s"} for a suggestion.`));
  } else if (adv.level === null) {
    s.append(vidH("p", "vid-hint", `Your lowest score was ${adv.min.toFixed(2)}, below every level with some room to spare. Add more samples in a quiet room.`));
  } else if (adv.level === st.strictness) {
    s.append(vidH("p", "vid-hint", `Your lowest score was ${adv.min.toFixed(2)}. ${adv.level[0].toUpperCase() + adv.level.slice(1)} is the best fit.`));
  } else {
    s.append(vidH("p", "vid-hint", `Your lowest score was ${adv.min.toFixed(2)}, so ${adv.level} is safe for you.`));
    const use = vidBtn("Use " + adv.level, "ghost", async () => {
      try { VID.st = await (await api("/api/voice/id/strictness", { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ level: adv.level }) })).json(); VID.note = ""; }
      catch (e) { VID.note = e.message; }
      vidRender();
    });
    use.dataset.keep = "advise";
    s.append(use);
  }
  box.append(s);

  if (VID.recent.length) {
    const rc = vidH("div", "vid-block");
    rc.append(vidH("h3", "", "Recent checks"));
    const names = { match: "you", uncertain: "not sure", other: "someone else", short: "too short", off: "no check" };
    const ul = vidH("ul", "vid-recent");
    VID.recent.slice(0, 5).forEach(c => ul.append(vidH("li", "vid-fine " + c.band,
      `${vidAgo(c.at)}: ${names[c.band] || c.band}${c.score ? ", score " + c.score.toFixed(2) : ""}`)));
    rc.append(ul);
    box.append(rc);
  }

  const a = vidH("div", "vid-actions");
  a.append(vidBtn("Add more samples", "ghost", () => { VID.mode = "enroll"; VID.step = st.samples % VID_PHRASES.length; VID.note = ""; vidRender(); }));
  if (!VID.confirm) {
    a.append(vidBtn("Delete my voice", "ghost vid-danger", () => { VID.confirm = true; vidRender(); }));
  } else {
    a.append(vidH("span", "vid-hint", "Delete your voiceprint?"));
    const yes = vidBtn("Delete", "ghost vid-danger", async () => {
      try { VID.st = await (await api("/api/voice/id", { method: "DELETE" })).json(); VID.mode = "enroll"; VID.step = 0; VID.note = "Your voice was deleted."; }
      catch (e) { VID.note = e.message; }
      VID.confirm = false; VID.result = null; VID.scores = []; VID.recent = []; vidRender();
    });
    yes.dataset.keep = "del";
    a.append(yes, vidBtn("Keep", "ghost", () => { VID.confirm = false; vidRender(); }));
  }
  box.append(a);
}

// A row in the account menu opens it.
(function vidMount() {
  const anchor = document.getElementById("acct-add");
  if (!anchor || document.getElementById("acct-voiceid")) return;
  const b = vidBtn("Voice ID…", "row", () => vidOpen(document.getElementById("rail-acct")));
  b.id = "acct-voiceid"; b.setAttribute("role", "menuitem");
  anchor.after(b);
})();
