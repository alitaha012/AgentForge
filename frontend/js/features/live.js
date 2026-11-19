/* ===== live conversation =================================================
   Hands-free: the browser listens, decides when you have stopped talking,
   sends, speaks the reply, and lets you talk over it.

   Why it is built this way, and not the way the voice-agent guides describe.
   Those are written for a phone bot answering in half a second, and the
   trick they all turn on is streaming the model's tokens into the speaker
   as they arrive. Nothing here streams tokens: the interview is a plain
   JSON POST and a run's answer arrives as one `final` event at the end, on
   top of ~15s of Hermes process start that `hermes proxy` cannot remove for
   a Claude login. There is no stream to overlap speech with.

   So the latency of the answer is fixed, and the design spends its effort
   on the three things that are not:

     - your turn needs no button. The listener below ends it for you, which
       is the one piece of latency genuinely available to remove.
     - the wait stops being silent. A run already streams events the whole
       way through, and spoken as they arrive they turn a minute of nothing
       into a minute of being told what is happening. For an agent this
       slow that matters more than shaving the first word.
     - you can talk over it. Someone who has heard enough must be able to
       cut in, and that has to work while the agent is mid-sentence.

   Audio in is transcribed on this machine by faster-whisper; audio out is
   the browser's own speech synthesiser. Nothing spoken leaves the laptop,
   which is the promise the rest of the app makes about team data and would
   be an odd one to break for the microphone.
*/

/* ---------------------------------------------------------------- state */
let liveOn = false;
let liveCfg = null;                 // thresholds from /api/voice
let liveAudio = null;               // { ctx, stream, analyser, buf, raf }
let liveRec = null;                 // MediaRecorder for the current turn
let liveChunks = [];
let liveTurn = null;                // the state machine's state
let liveLang = "";                  // language of the last thing transcribed
let liveSpeaking = false;           // the agent has the floor
let liveQueue = [];                 // chunks waiting to be spoken
let liveBusy = false;               // a turn is in flight with the agent

/* ============================ pure logic ================================
   The two things worth testing are here and take no microphone: when a turn
   opens and closes, and how a reply is cut up for speaking. Everything
   below them is plumbing around the Web Audio API. */

/* Sentence-ish chunks, so speaking can start before the whole reply is
   read, and so a cancelled reply stops at a sensible place rather than
   mid-word.

   The naive split -- break on every `.` -- mangles exactly the text this
   app produces: `returns_analysis.md`, `6.0%`, `e.g.`, `AM-2200`. A full
   stop only ends a sentence when what follows looks like a new one. */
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
    // Arabic full stop and question mark read as sentence ends too: this
    // app is used in Arabic, and a reply never spoken in sentences is a
    // reply never paused for breath.
    if (".!?؟۔".indexOf(ch) === -1) continue;
    const next = clean[i + 1];
    if (next && next !== " ") continue;             // 6.0% / file.md
    const word = clean.slice(start, i).split(" ").pop().toLowerCase();
    if (ch === "." && LIVE_ABBREV.has(word.replace(/[^a-z.]/g, ""))) continue;
    if (ch === "." && /^[a-z]$/.test(word)) continue;   // an initial
    const piece = clean.slice(start, i + 1).trim();
    if (piece) out.push(piece);
    start = i + 1;
  }
  const rest = clean.slice(start).trim();
  if (rest) out.push(rest);

  // Anything still too long to wait through gets broken at a comma or a
  // semicolon -- a seam a listener hears as a pause rather than a cut.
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

/* When a turn starts and ends.

   One frame of loudness means nothing -- a chair creaks, a door goes. A
   turn opens only on speech sustained across frames, and closes only on
   silence sustained across frames. The same rule guards an interruption,
   with a longer threshold: starting a turn on a cough costs one wasted
   transcription, but cutting the agent off on a cough loses what it was
   saying, so an interruption has to be meant.

   Pure on purpose: `now` is passed in, so a test can drive a whole
   conversation in a loop without waiting for one. */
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
    // When they began speaking, which is earlier than when we believed
    // them. The gap is the threshold we just cleared, and charging them for
    // it twice is what made a real interruption count as a stray noise: an
    // interruption spends `barge_ms` proving itself and then had to find
    // `min_utterance_ms` of speech on top.
    s.spokeFrom = s.loudSince === null ? now : s.loudSince;
    s.quietSince = null;
    return { state: s, emit: agentSpeaking ? "barge" : "open" };
  }

  // open
  if (loud) { s.quietSince = null; }
  else if (s.quietSince === null) { s.quietSince = now; }

  const tooLong = now - s.startedAt >= cfg.max_utterance_ms;
  const settled = s.quietSince !== null && now - s.quietSince >= cfg.silence_ms;
  if (!tooLong && !settled) return { state: s, emit: "" };

  // How long they SPOKE: from when they started to when they stopped.
  // Neither end was right before. Measuring to `now` included the silence
  // that ended the turn, and since that silence is 700ms and the minimum is
  // 350ms, every turn cleared the bar and the guard below never fired once,
  // for any input. Measuring from `startedAt` then charged an interruption
  // twice over.
  //
  // The recorder still starts at `startedAt`, so the opening fraction of an
  // interruption is not in the clip. That is a real limit of starting to
  // record only once we are sure, and it is why the threshold for being
  // sure is as low as it can be while still ignoring a cough.
  const from = s.spokeFrom === undefined ? s.startedAt : s.spokeFrom;
  const spoke = (s.quietSince === null ? now : s.quietSince) - from;
  s.phase = "idle";
  s.loudSince = null;
  s.quietSince = null;
  // Too short to be a sentence: a click, a breath, the start of a word
  // someone thought better of. Throwing it away costs nothing; sending it
  // puts "you" or "thank you" in front of the agent.
  return { state: s, emit: spoke < cfg.min_utterance_ms ? "discard" : "close" };
}

/* Loudness of one frame, 0..1. RMS rather than peak: peak reacts to a
   single sharp sample, which is what a keystroke on the same desk is. */
function frameLevel(buf) {
  if (!buf || !buf.length) return 0;
  let sum = 0;
  for (let i = 0; i < buf.length; i++) {
    const v = (buf[i] - 128) / 128;
    sum += v * v;
  }
  return Math.sqrt(sum / buf.length);
}

/* ============================ the speaker =============================== */

/* One seam for every word the app says out loud.

   It is the browser's own synthesiser today: free, offline, instant, and it
   keeps the promise that nothing spoken leaves the machine. The voices are
   plain, and in Arabic they are plainer still, so this is the function to
   replace when a better one is worth its cost -- a local Piper model, or a
   cloud voice for whoever is willing to send audio out. Everything else in
   this file goes through here, so that is a one-function change. */
function liveVoice(text, lang) {
  if (typeof speechSynthesis === "undefined") return null;
  const u = new SpeechSynthesisUtterance(text);
  if (lang) u.lang = lang.length === 2 ? lang + "-" + lang.toUpperCase() : lang;
  u.rate = 1.03;                    // a touch above default reads as brisk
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

/* Stop talking, now, and drop whatever was still queued. Called when the
   person interrupts, and when live mode is switched off. */
function liveHush() {
  liveQueue = [];
  liveSpeaking = false;
  try { if (typeof speechSynthesis !== "undefined") speechSynthesis.cancel(); }
  catch { /* nothing to cancel */ }
}

/* ============================ run narration ============================= */

/* A run's events, spoken as they arrive.

   Asking the server which lines are worth hearing would be a round trip per
   event on a connection that is already streaming, so the rule is mirrored
   here -- and the server's version is the one under test, with this kept
   deliberately small enough to read against it. */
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
  return `${lead} ${f.length} files.`;      // a read-out file list is noise
}

let liveLastSaid = [];

/* The one hook a streaming run needs. */
function liveOnEvent(ev) {
  if (!liveOn) return;
  if (ev && ev.kind === "run_started") { liveBusy = true; liveLastSaid = []; }
  if (ev && (ev.kind === "run_finished" || ev.kind === "final")) liveBusy = false;
  const line = liveNarrate(ev);
  if (!line) return;
  if (liveLastSaid.includes(line)) return;   // three agents, one sentence
  liveLastSaid = [line, liveLastSaid[0]].filter(Boolean);
  liveSpeak(line);
}

/* ============================ the listener ============================== */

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
    // Echo cancellation is what stops the agent hearing itself through the
    // laptop speakers and treating its own voice as an interruption. It is
    // the first line of defence; the noise floor and barge threshold are
    // the second, because cancellation is never total on open speakers.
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
    try { liveRec.stop(); } catch { /* already stopping */ }
  }
  liveRec = null;
  if (liveAudio) {
    cancelAnimationFrame(liveAudio.raf);
    liveAudio.stream.getTracks().forEach(t => t.stop());   // mic light off
    try { liveAudio.ctx.close(); } catch { /* already closed */ }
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
  liveRec.stop();                      // onstop sends, or drops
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
    return;                            // a dropped turn is not worth a bubble
  }
  if (!out.text) { liveStatus("listening"); return; }
  liveLang = out.language || liveLang;
  // Straight into the composer and away: in live mode the spoken sentence
  // IS the message. The draft-first rule belongs to the mic button, where a
  // person is watching the box they dictated into.
  const box = $("input");
  if (box) { box.value = out.text; box.dispatchEvent(new Event("input")); }
  liveStatus("working");
  const form = $("composer");
  if (form) form.requestSubmit();
}

/* ============================ the strip ================================= */

const LIVE_WORDS = {
  off: "",
  listening: "Listening",
  hearing: "Hearing you…",
  thinking: "Sending…",
  working: "Working…",
  speaking: "Speaking — talk over it to interrupt",
};

function liveStatus(state) {
  const bar = $("livebar");
  if (!bar) return;
  bar.dataset.state = state;
  bar.textContent = LIVE_WORDS[state] || "";
  bar.hidden = state === "off";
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
