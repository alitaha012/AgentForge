let liveOn = false;
let liveCfg = null;
let liveAudio = null;
let liveRec = null;
let liveChunks = [];
let liveTurn = null;
let liveLang = "";
let liveSpeaking = false;
let liveQueue = [];
let liveBusy = false;


const LIVE_ABBREV = new Set([
  "mr", "mrs", "ms", "dr", "prof", "st", "e.g", "i.e", "etc", "vs", "no",
  "fig", "approx", "dept", "inc", "ltd", "co", "jan", "feb", "mar", "apr",
  "jun", "jul", "aug", "sep", "sept", "oct", "nov", "dec",
]);

function splitForSpeech(text, maxChars = 240) {
  const clean = String(text == null ? "" : text).replace(/\s+/g, " ").trim();
  if (!clean) return [];
  const out = [];
  let start = 0;
  for (let i = 0; i < clean.length; i++) {
    const ch = clean[i];


    if (".!?؟۔".indexOf(ch) === -1) continue;
    const next = clean[i + 1];
    if (next && next !== " ") continue;
    const word = clean.slice(start, i).split(" ").pop().toLowerCase();
    if (ch === "." && LIVE_ABBREV.has(word.replace(/[^a-z.]/g, ""))) continue;
    if (ch === "." && /^[a-z]$/.test(word)) continue;
    const piece = clean.slice(start, i + 1).trim();
    if (piece) out.push(piece);
    start = i + 1;
  }
  const rest = clean.slice(start).trim();
  if (rest) out.push(rest);


  const sized = [];
  for (const piece of out) {
    let p = piece;
    while (p.length > maxChars) {
      const window = p.slice(0, maxChars);
      let at = Math.max(window.lastIndexOf("; "), window.lastIndexOf(", "),
                        window.lastIndexOf("، "));
      if (at < maxChars * 0.4) at = window.lastIndexOf(" ");
      if (at <= 0) break;
      sized.push(p.slice(0, at + 1).trim());
      p = p.slice(at + 1).trim();
    }
    if (p) sized.push(p);
  }
  return sized;
}


function stepTurn(state, input, cfg) {
  const s = Object.assign({ phase: "idle", loudSince: null, quietSince: null,
                            startedAt: 0, spokeFrom: 0 }, state || {});
  const { loud, now, agentSpeaking } = input;
  const open = agentSpeaking ? cfg.barge_ms : cfg.speech_ms;

  if (s.phase === "idle") {
    if (!loud) { s.loudSince = null; return { state: s, emit: "" }; }
    if (s.loudSince === null) s.loudSince = now;
    if (now - s.loudSince < open) return { state: s, emit: "" };
    s.phase = "open";
    s.startedAt = now;


    s.spokeFrom = s.loudSince === null ? now : s.loudSince;
    s.quietSince = null;
    return { state: s, emit: agentSpeaking ? "barge" : "open" };
  }


  if (loud) { s.quietSince = null; }
  else if (s.quietSince === null) { s.quietSince = now; }

  const tooLong = now - s.startedAt >= cfg.max_utterance_ms;
  const settled = s.quietSince !== null && now - s.quietSince >= cfg.silence_ms;
  if (!tooLong && !settled) return { state: s, emit: "" };


  const from = s.spokeFrom === undefined ? s.startedAt : s.spokeFrom;
  const spoke = (s.quietSince === null ? now : s.quietSince) - from;
  s.phase = "idle";
  s.loudSince = null;
  s.quietSince = null;


  return { state: s, emit: spoke < cfg.min_utterance_ms ? "discard" : "close" };
}


function frameLevel(buf) {
  if (!buf || !buf.length) return 0;
  let sum = 0;
  for (let i = 0; i < buf.length; i++) {
    const v = (buf[i] - 128) / 128;
    sum += v * v;
  }
  return Math.sqrt(sum / buf.length);
}


function liveVoice(text, lang) {
  if (typeof speechSynthesis === "undefined") return null;
  const u = new SpeechSynthesisUtterance(text);
  if (lang) u.lang = lang.length === 2 ? lang + "-" + lang.toUpperCase() : lang;
  u.rate = 1.03;
  speechSynthesis.speak(u);
  return u;
}

function liveSpeak(text, { interrupt = false } = {}) {
  if (!liveOn || !text) return;
  if (interrupt) liveHush();
  const chunks = splitForSpeech(text);
  if (!chunks.length) return;
  liveQueue.push(...chunks);
  liveDrain();
}

function liveDrain() {
  if (liveSpeaking || !liveQueue.length) return;
  const next = liveQueue.shift();
  liveSpeaking = true;
  liveStatus("speaking");
  const u = liveVoice(next, liveLang);
  if (!u) { liveSpeaking = false; liveQueue = []; return; }
  const done = () => {
    liveSpeaking = false;
    if (liveQueue.length) liveDrain();
    else liveStatus(liveBusy ? "working" : "listening");
  };
  u.onend = done;
  u.onerror = done;
}


function liveHush() {
  liveQueue = [];
  liveSpeaking = false;
  try { if (typeof speechSynthesis !== "undefined") speechSynthesis.cancel(); }
  catch {  }
}


const LIVE_SPOKEN = new Set(["parallel", "agent_result", "error", "unverified",
                             "produced", "files_produced", "final", "blocked",
                             "resumed"]);

function liveName(n) { return String(n || "").replace(/[_-]+/g, " ").trim(); }

function liveNarrate(ev) {
  if (!ev || !LIVE_SPOKEN.has(ev.kind)) return "";
  const who = liveName(ev.agent);
  const files = ev.files || [];
  const head = String(ev.text || "").replace(/\s+/g, " ").trim();
  switch (ev.kind) {
    case "final": return head;
    case "parallel": {
      const n = head.match(/^\s*(\d+)/);
      return n ? `${n[1]} agents are working at once.`
               : "Several agents are working at once.";
    }
    case "agent_result": {
      const first = head.split(/(?<=[.!?])\s/)[0] || "";
      return first ? `${who} finished. ${first.slice(0, 200)}`
                   : `${who} finished.`;
    }
    case "produced": return liveFiles(`${who} wrote`, files);
    case "files_produced": return liveFiles("Ready", files);
    case "resumed": return "Picking up where the last run stopped.";
    default: {
      const first = head.split(/(?<=[.!?])\s/)[0] || "something went wrong";
      return `${who ? who + ": " : ""}${first.slice(0, 200)}`;
    }
  }
}

function liveFiles(lead, files) {
  const f = (files || []).filter(Boolean);
  if (!f.length) return "";
  if (f.length === 1) return `${lead} ${f[0]}.`;
  if (f.length === 2) return `${lead} ${f[0]} and ${f[1]}.`;
  return `${lead} ${f.length} files.`;
}

let liveLastSaid = [];


function liveOnEvent(ev) {
  if (!liveOn) return;
  if (ev && ev.kind === "run_started") { liveBusy = true; liveLastSaid = []; }
  if (ev && (ev.kind === "run_finished" || ev.kind === "final")) liveBusy = false;
  const line = liveNarrate(ev);
  if (!line) return;
  if (liveLastSaid.includes(line)) return;
  liveLastSaid = [line, liveLastSaid[0]].filter(Boolean);
  liveSpeak(line);
}


async function liveStart() {
  const status = await micSupported();
  if (!status.available) {
    bubble("system", status.install || "Voice input is not set up.");
    return false;
  }
  liveCfg = status.live || {
    speech_ms: 120, silence_ms: 700, min_utterance_ms: 350,
    max_utterance_ms: 30000, barge_ms: 320, noise_floor: 0.014,
  };
  if (!navigator.mediaDevices?.getUserMedia) {
    bubble("system", "This browser will not give the page a microphone. On "
                   + "Chrome that usually means the page is not on localhost "
                   + "or https.");
    return false;
  }
  let stream;
  try {


    stream = await navigator.mediaDevices.getUserMedia({
      audio: { echoCancellation: true, noiseSuppression: true,
               autoGainControl: true },
    });
  } catch (e) {
    bubble("system", e.name === "NotAllowedError"
      ? "Microphone permission was refused. Allow it in the browser's "
        + "address bar, then turn live mode on again."
      : "No microphone was found.");
    return false;
  }

  const Ctx = window.AudioContext || window.webkitAudioContext;
  const ctx = new Ctx();
  const src = ctx.createMediaStreamSource(stream);
  const analyser = ctx.createAnalyser();
  analyser.fftSize = 1024;
  src.connect(analyser);
  liveAudio = { ctx, stream, analyser,
                buf: new Uint8Array(analyser.frequencyBinCount), raf: 0 };
  liveTurn = { phase: "idle", loudSince: null, quietSince: null, startedAt: 0 };
  liveOn = true;
  liveListen();
  liveStatus("listening");
  return true;
}

function liveStop() {
  liveOn = false;
  liveHush();
  if (liveRec && liveRec.state === "recording") {
    try { liveRec.stop(); } catch {  }
  }
  liveRec = null;
  if (liveAudio) {
    cancelAnimationFrame(liveAudio.raf);
    liveAudio.stream.getTracks().forEach(t => t.stop());
    try { liveAudio.ctx.close(); } catch {  }
    liveAudio = null;
  }
  liveStatus("off");
}

function liveListen() {
  if (!liveOn || !liveAudio) return;
  const { analyser, buf } = liveAudio;
  analyser.getByteTimeDomainData(buf);
  const level = frameLevel(buf);
  const loud = level >= liveCfg.noise_floor;
  liveMeter(level, loud);
  const { state, emit } = stepTurn(
    liveTurn, { loud, now: Date.now(), agentSpeaking: liveSpeaking }, liveCfg);
  liveTurn = state;
  if (emit === "barge") { liveHush(); liveOpenTurn(); liveStatus("hearing"); }
  else if (emit === "open") { liveOpenTurn(); liveStatus("hearing"); }
  else if (emit === "close") liveCloseTurn(true);
  else if (emit === "discard") liveCloseTurn(false);
  liveAudio.raf = requestAnimationFrame(liveListen);
}

function liveOpenTurn() {
  if (!liveAudio || (liveRec && liveRec.state === "recording")) return;
  liveChunks = [];
  try { liveRec = new MediaRecorder(liveAudio.stream); }
  catch { liveRec = null; return; }
  liveRec.ondataavailable = (e) => { if (e.data.size) liveChunks.push(e.data); };
  liveRec.onstop = () => liveSendTurn();
  liveRec.start();
}

function liveCloseTurn(keep) {
  if (!liveRec || liveRec.state !== "recording") return;
  liveRec.keep = keep;
  liveRec.stop();
  liveStatus(keep ? "thinking" : "listening");
}

async function liveSendTurn() {
  const rec = liveRec;
  liveRec = null;
  if (!rec || !rec.keep || !liveChunks.length) return;
  const blob = new Blob(liveChunks, { type: rec.mimeType || "audio/webm" });
  liveChunks = [];
  const body = new FormData();
  body.append("clip", blob,
              "clip." + ((rec.mimeType || "").includes("mp4") ? "mp4" : "webm"));
  if (liveLang) body.append("language", liveLang);
  let out;
  try {
    out = await (await api("/api/voice", { method: "POST", body })).json();
  } catch {
    liveStatus("listening");
    return;
  }
  if (!out.text) {
    liveEmpties += 1;
    liveStatus("missed");
    if (liveEmpties === 3) {
      bubble("system", "I can hear something but nothing is coming back as "
                     + "words. Three things cause it: the browser is on the "
                     + "wrong input device, the speech is shorter than the "
                     + "half second whisper needs, or the tiny model is "
                     + "struggling — set AGENTFORGE_WHISPER_MODEL=base in "
                     + ".env and restart. The server log now prints the clip "
                     + "length and peak level for every attempt.");
    }
    return;
  }
  liveEmpties = 0;
  liveLang = out.language || liveLang;


  const box = $("input");
  if (box) { box.value = out.text; box.dispatchEvent(new Event("input")); }
  liveStatus("working");
  const form = $("composer");
  if (form) form.requestSubmit();
}


const LIVE_WORDS = {
  off: "",
  listening: "Listening",
  hearing: "Hearing you…",
  thinking: "Sending…",
  working: "Working…",
  speaking: "Speaking — talk over it to interrupt",
  missed: "Didn't catch that — still listening",
};

let liveEmpties = 0;

function liveStatus(state) {
  const bar = $("livebar");
  const txt = $("livetext");
  if (!bar) return;
  bar.dataset.state = state;
  if (txt) txt.textContent = LIVE_WORDS[state] || "";
  bar.hidden = state === "off";
}

function liveMeter(level, over) {
  const m = $("livemeter");
  if (!m) return;
  const floor = (liveCfg && liveCfg.noise_floor) || 0.014;
  const fill = Math.max(0, Math.min(1, level / (floor * 5)));
  const bar = m.firstElementChild;
  if (bar) bar.style.width = (fill * 100).toFixed(0) + "%";
  m.dataset.over = over ? "1" : "0";
  m.title = "level " + level.toFixed(3) + " · threshold " + floor;
}

async function liveToggle() {
  const btn = $("golive");
  if (liveOn) {
    liveStop();
    if (btn) { btn.classList.remove("on"); btn.setAttribute("aria-pressed", "false"); }
    return;
  }
  if (btn) btn.disabled = true;
  const ok = await liveStart();
  if (btn) {
    btn.disabled = false;
    btn.classList.toggle("on", ok);
    btn.setAttribute("aria-pressed", ok ? "true" : "false");
  }
  if (ok) {
    bubble("system", "Live mode is on. Just talk — I'll send when you stop, "
                   + "say what's happening while the team works, and you can "
                   + "talk over me to cut in.");
  }
}
