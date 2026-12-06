let liveOn = false;
let liveCfg = null;
let liveListener = null;
let liveSettle = 0;
let liveSaid = "";
let liveSaidEnd = 0;
let liveLang = "";
let liveSpeaking = false;
let liveQueue = [];
let liveBusy = false;
let liveSpeaker = null;
let liveSpeakRate = Math.min(1.6, Math.max(0.7, Number(prefs().speakRate) || 1.0));
let livePttOn = !!prefs().pushToTalk;
let liveAutoLang = prefs().autoLang !== false;
let liveWakeWord = !!prefs().wakeWord;
let liveWakePhrase = String(prefs().wakePhrase || "let start build");
let standbyListener = null;
let standbySuppressRestart = false;

const LIVE_ABBREV = new Set([
  "mr", "mrs", "ms", "dr", "prof", "st", "e.g", "i.e", "etc", "vs", "no",
  "fig", "approx", "dept", "inc", "ltd", "co", "jan", "feb", "mar", "apr",
  "jun", "jul", "aug", "sep", "sept", "oct", "nov", "dec",
]);

function splitForSpeech(text, maxChars = 240, firstChars = 100) {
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
  // The first piece is what the person waits for, so keep it short: a long
  // opening sentence is cut at a comma so audio starts after about a
  // clause, and the rest is made while that plays.
  if (firstChars > 0 && sized.length && sized[0].length > firstChars * 1.4) {
    const first = sized[0];
    const window = first.slice(0, Math.round(firstChars * 1.4));
    const at = Math.max(window.lastIndexOf(", "), window.lastIndexOf("; "),
                        window.lastIndexOf("، "), window.lastIndexOf(": "));
    if (at >= firstChars * 0.4) {
      sized.splice(0, 1, first.slice(0, at + 1).trim(), first.slice(at + 1).trim());
    }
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

// Where the time goes in one turn: end of speech, text back from whisper,
// reply received, first audio. Kept in window.voiceTurns (last 20) and
// printed to the console, so real latency can be read from a real session.
const liveTurn = { end: 0, heard: 0, final: 0, audio: 0 };
window.voiceTurns = window.voiceTurns || [];

function liveMark(name) {
  const now = Date.now();
  if (name === "end") {
    liveTurn.end = now; liveTurn.heard = liveTurn.final = liveTurn.audio = 0;
    return;
  }
  if (!liveTurn.end || liveTurn[name]) return;
  liveTurn[name] = now;
  if (name !== "audio") return;
  const t = liveTurn;
  const row = {
    stt_ms: t.heard ? t.heard - t.end : null,
    reply_ms: t.heard && t.final ? t.final - t.heard : null,
    tts_ms: t.final ? t.audio - t.final : null,
    total_ms: t.audio - t.end,
  };
  window.voiceTurns.push(row);
  if (window.voiceTurns.length > 20) window.voiceTurns.shift();
  console.info("voice turn", row);
  t.end = 0;
}

// Barge-in log: every time the person (or the room) interrupts the reply, and
// what the next transcript turned out to be, so false interruptions from
// speaker echo can be counted instead of guessed. Read it with voiceBargeStats().
window.voiceBarges = window.voiceBarges || [];

function liveBargeNote() {
  window.voiceBarges.push({ at: Date.now(), result: "" });
  if (window.voiceBarges.length > 100) window.voiceBarges.shift();
}

function liveBargeResolve(result) {
  const open = window.voiceBarges.filter((b) => !b.result && Date.now() - b.at < 8000);
  if (open.length) open[open.length - 1].result = result;
}

function voiceBargeStats(list) {
  const rows = list || window.voiceBarges;
  const n = (r) => rows.filter((b) => b.result === r).length;
  const total = rows.length;
  return { barges: total, real: n("real"), echo: n("echo"), nothing: n("nothing"),
           unresolved: rows.filter((b) => !b.result).length,
           false_rate: total ? Math.round(100 * (n("echo") + n("nothing")) / total) : 0 };
}

// Speaker test: stay silent while the assistant reads a long passage. Every
// interruption in that time is false. Run `await voiceEchoTest()` in the
// console with live mode on and the speakers (not headphones) at your usual volume.
async function voiceEchoTest(rounds = 2) {
  if (!liveOn) { console.warn("Turn live mode on first."); return null; }
  const text = "This is an echo test. Please stay quiet while I read. "
    + "The quick brown fox jumps over the lazy dog near the river bank. "
    + "Agents are working on the report, and the numbers will be ready soon. "
    + "I will keep talking for a little while so that any false interruption can show up.";
  const start = window.voiceBarges.length;
  for (let i = 0; i < rounds; i++) {
    liveSpeak(text);
    await new Promise((r) => setTimeout(r, 1500));
    while (liveSpeaking || liveQueue.length) await new Promise((r) => setTimeout(r, 300));
  }
  await new Promise((r) => setTimeout(r, 2500));
  const mine = window.voiceBarges.slice(start);
  const out = Object.assign({ rounds, false_barges: mine.length }, voiceBargeStats(mine));
  console.info("echo test", out);
  return out;
}

function liveSetRate(rate) {
  liveSpeakRate = Math.min(1.6, Math.max(0.7, Number(rate) || 1.0));
  savePref("speakRate", liveSpeakRate);
  if (liveSpeaker && liveSpeaker.setRate) liveSpeaker.setRate(liveSpeakRate);
}

function livePickSpeaker(cfg) {
  const want = (cfg && cfg.speak_engine) || "auto";
  if (want === "browser") return createBrowserSpeaker();
  if (want === "piper") return createPiperSpeaker({ rate: cfg.speak_rate });
  return (cfg && cfg.speak_available)
    ? createPiperSpeaker({ rate: cfg.speak_rate })
    : createBrowserSpeaker();
}

// What a voice should read: no markdown marks, links, code or emoji.
function speechText(text) {
  return String(text == null ? "" : text)
    .replace(/```[\s\S]*?```/g, " ")
    .replace(/`([^`]*)`/g, "$1")
    .replace(/!?\[([^\]]*)\]\([^)]*\)/g, "$1")
    .replace(/https?:\/\/\S+/g, " ")
    .replace(/^\s{0,3}(#{1,6}|[-*+>]|\d+[.)])\s+/gm, "")
    .replace(/[*_~#|]+/g, "")
    .replace(/[\p{Extended_Pictographic}\uFE0F\u200D]/gu, "")
    .replace(/\s+/g, " ").trim();
}

function liveSpeak(text, { interrupt = false } = {}) {
  text = speechText(text);
  if (!liveOn || !text) return;
  if (interrupt) liveHush();
  const chunks = splitForSpeech(text);
  if (!chunks.length) return;
  liveSaid = (liveSaid + " " + chunks.join(" ")).slice(-800);
  liveQueue.push(...chunks);
  liveDrain();
}

function liveLangConfident(p) {
  return typeof p === "number" && p >= 0.6;
}

function liveLangForRequest(lang, autoLang) {
  return autoLang ? (lang ? "~" + lang : "") : lang;
}

function liveNextLang(current, detected, probability, autoLang) {
  if (!detected) return current;
  if (autoLang && !liveLangConfident(probability)) return current;
  return detected;
}

function liveCaption(text) {
  const el = $("livecaption");
  if (el) el.textContent = text || "";
}

function liveSpeakLang(text, lang) {
  const ar = (String(text).match(/[\u0600-\u06ff\u0750-\u077f]/g) || []).length;
  const lat = (String(text).match(/[A-Za-z]/g) || []).length;
  if (ar > lat) return "ar";
  if (lat > ar && String(lang || "").toLowerCase().startsWith("ar")) return "en";
  return lang;
}

function liveDrain() {
  if (liveSpeaking || !liveQueue.length || !liveSpeaker) return;
  const next = liveQueue.shift();
  liveSpeaking = true;
  liveStatus("speaking");
  liveCaption(next);
  const u = liveSpeaker.speak(next, liveSpeakLang(next, liveLang));
  if (!u) { liveSpeaking = false; liveQueue = []; return; }
  const done = () => {
    liveSpeaking = false;
    liveSaidEnd = Date.now();
    if (liveQueue.length) liveDrain();
    else liveStatus(liveBusy ? "working" : "listening");
  };
  u.onend = done;
  u.onerror = done;
  u.onstart = () => liveMark("audio");
  if (liveQueue.length && liveSpeaker.prefetch) {
    liveSpeaker.prefetch(liveQueue[0], liveSpeakLang(liveQueue[0], liveLang));
  }
}

function liveHush() {
  liveQueue = [];
  liveSpeaking = false;
  liveSaidEnd = Date.now();
  liveCaption("");
  if (liveSpeaker) { try { liveSpeaker.stop(); } catch { } }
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
  if (ev && ev.kind === "final") liveMark("final");
  const line = liveNarrate(ev);
  if (!line) return;
  if (liveLastSaid.includes(line)) return;
  liveLastSaid = [line, liveLastSaid[0]].filter(Boolean);
  liveSpeak(line);
}

function livePickEngine(cfg, whisperReady) {
  const want = (cfg && cfg.engine) || "auto";
  if (want === "browser" && dictSupported()) return "browser";
  // auto: the server engine ends turns by itself (VAD + early guess), the
  // browser one only does when Chrome sends a final result.
  if (want === "auto" && !whisperReady && dictSupported()) return "browser";
  return "whisper";
}

function liveEchoOf(text) {
  if (!liveSaid) return false;
  const recent = liveSpeaking || liveQueue.length > 0
    || Date.now() - liveSaidEnd < 4000;
  return recent && echoLikely(text, liveSaid);
}

const LIVE_STOP = new Set(["stop", "wait", "pause", "enough", "quiet",
                           "cancel", "توقف", "استنى", "بس"]);

function liveShow(text) {
  const box = $("input");
  if (!box) return;
  box.value = text;
  box.dispatchEvent(new Event("input"));
}

const LIVE_FILLERS = new Set([
  "mm", "mmm", "mmmm", "hm", "hmm", "hmmm", "mhm", "mmhmm", "mmhm", "um", "umm", "uh", "uhh", "uhm",
  "er", "erm", "ah", "aah", "eh", "ehh", "ehm", "uhhuh", "huh",
  "ممم", "مم", "هم", "همم", "هممم", "امم", "اممم", "ام", "ااا", "اا", "اه", "آه", "اههه", "ايه",
]);

function liveWords(text) {
  return String(text || "").toLowerCase()
    .replace(/[^\p{L}\p{N}\s]/gu, "").split(/\s+/).filter(Boolean);
}

// "hmm", "mm-hmm", "ممم": the person is thinking, not saying something.
function liveIsFiller(text) {
  const w = liveWords(text);
  return w.length > 0 && w.every((x) => LIVE_FILLERS.has(x));
}

// "I want a plan for... um": the sentence is not over yet.
function liveTrailsOff(text) {
  const t = String(text || "").trim();
  if (/(\.\.\.|…|,|،)$/.test(t)) return true;
  const w = liveWords(t);
  return w.length > 0 && LIVE_FILLERS.has(w[w.length - 1]);
}

let liveHeld = "", liveHeldTimer = 0;

function liveHeard(text, settled) {
  let clean = String(text == null ? "" : text).replace(/\s+/g, " ").trim();
  if (!clean) return;
  if (liveIsFiller(clean)) {
    // Thinking noise: not a turn, and not a reason to cut off a held sentence.
    liveStatus(liveHeld ? "hearing" : (liveBusy ? "working" : "listening"));
    return;
  }
  clearTimeout(liveHeldTimer);
  if (liveHeld) { clean = (liveHeld + " " + clean).trim(); liveHeld = ""; }
  if (!settled && liveTrailsOff(clean) && !liveEchoOf(clean)) {
    liveHeld = clean;
    liveShow(clean);
    liveStatus("hearing");
    liveHeldTimer = setTimeout(() => {
      const t = liveHeld; liveHeld = "";
      if (t) liveHeard(t.replace(/\s*(\.\.\.|…|,|،)+$/, "").replace(/\s+\S+$/, (m) => LIVE_FILLERS.has(liveWords(m)[0]) ? "" : m).trim() || t, true);
    }, liveCfg.slow_ms || 1300);
    return;
  }
  if (liveEchoOf(clean)) {
    liveBargeResolve("echo");
    liveStatus(liveBusy ? "working" : "listening");
    return;
  }
  liveBargeResolve("real");
  liveMark("heard");
  liveShow(clean);
  liveStatus("working");
  const form = $("composer");
  if (form) form.requestSubmit();
}

function liveTake() {
  if (!liveOn || !liveListener) return;
  const text = liveListener.take();
  if (text) liveHeard(text);
}

function liveOnText({ final, interim }) {
  if (!liveOn) return;
  clearTimeout(liveSettle);
  const heard = (final + " " + interim).replace(/\s+/g, " ").trim();
  if (!heard) return;
  const talking = liveSpeaking || liveQueue.length > 0;
  if (liveEchoOf(heard)) { liveListener.discard(); return; }
  const words = speechWords(heard);
  if (talking) {
    if (words.length === 1 && LIVE_STOP.has(words[0])) {
      liveHush();
      liveListener.discard();
      liveStatus("listening");
      return;
    }
    if (words.length < 2) return;
    liveHush();
  }
  liveShow(heard);
  liveStatus("hearing");
  if (!interim) liveSettle = setTimeout(liveTake, liveCfg.silence_ms);
}

function liveMissed() {
  liveBargeResolve("nothing");
  liveEmpties += 1;
  liveStatus("missed");
  if (liveEmpties === 3) {
    bubble("system", "I can hear something but nothing is coming back as "
                   + "words. Three things cause it: the browser is on the "
                   + "wrong input device, the speech is shorter than the "
                   + "half second whisper needs, or the speech model is "
                   + "struggling — set AGENTFORGE_WHISPER_MODEL=small (or "
                   + "large-v3-turbo) in .env and restart. The server log "
                   + "prints the clip length and peak level for every attempt.");
  }
}

let liveFails = 0;
let liveMicLost = false;
if (typeof navigator !== "undefined" && navigator.mediaDevices
    && navigator.mediaDevices.addEventListener) {
  navigator.mediaDevices.addEventListener("devicechange", () => {
    if (liveMicLost && !liveOn) { liveMicLost = false; liveToggle(); }
  });
}
function liveOnFail(reason) {
  liveFails += 1;
  liveStatus("listening");
  if (liveFails % 3 !== 1) return;
  bubble("system", reason === "timeout"
    ? "The speech model did not answer in time, so that sentence was lost. "
      + "It may still be loading, or the GPU is busy; say it again. If this "
      + "keeps happening, set AGENTFORGE_WHISPER_MODEL=small in .env."
    : reason === "server"
    ? "The speech model reported an error, so that sentence was lost. The "
      + "server log has the reason; say it again."
    : "Could not reach the server, so that sentence was lost. Check that "
      + "AgentForge is still running, then say it again.");
}

function liveOnListenError(code) {
  if (code === "mic-lost") {
    bubble("system", "The microphone was disconnected or taken by another "
                   + "app. Live mode is waiting: plug it back in (or pick "
                   + "another input) and it will restart by itself.");
    liveMicLost = true;
    if (liveOn) liveToggle();
    return;
  }
  const refused = code === "not-allowed" || code === "service-not-allowed";
  bubble("system", refused
    ? "Microphone permission was refused. Allow it in the browser's address "
      + "bar, then turn live mode on again."
    : code === "no-mic" ? "No microphone was found."
    : "Live mode stopped: " + code);
  if (liveOn) liveToggle();
}

async function liveStart() {
  standbyStop();
  if (typeof vgLoad === "function") await vgLoad();
  const status = await micSupported();
  liveCfg = Object.assign({
    speech_ms: 120, silence_ms: 700, early_ms: 300, turn_mode: "extend", fast_ms: 400, slow_ms: 1300, min_utterance_ms: 350,
    max_utterance_ms: 30000, barge_ms: 200, noise_floor: 0.014,
  }, status.live || {});
  liveCfg.speak_engine = (status.speak || {}).engine || "auto";
  liveCfg.speak_available = !!(status.speak || {}).available;
  liveCfg.speak_rate = liveSpeakRate;
  liveCfg.capture = livePttOn ? "ptt" : "auto";
  const engine = livePickEngine(liveCfg, !!status.available);

  if (engine === "whisper") {
    if (!status.available) {
      bubble("system", status.install || "Voice input is not set up.");
      return false;
    }
    if (!navigator.mediaDevices?.getUserMedia) {
      bubble("system", "This browser will not give the page a microphone. On "
                     + "Chrome that usually means the page is not on "
                     + "localhost or https.");
      return false;
    }
  }

  liveEmpties = 0;
  liveSaid = "";
  liveOn = true;
  liveSpeaker = livePickSpeaker(liveCfg);
  const meter = $("livemeter");
  if (meter) meter.hidden = engine === "browser";

  liveListener = engine === "browser"
    ? createBrowserListener({
        lang: liveCfg.lang || navigator.language || "en-US",
        onText: liveOnText,
        onError: liveOnListenError,
        onEnd: () => { if (liveOn) liveOnListenError("the speech engine ended"); },
      })
    : createWhisperListener({
        cfg: liveCfg,
        language: () => liveLangForRequest(liveLang || (navigator.language || "").slice(0, 2).toLowerCase(), liveAutoLang),
        verify: () => VG.on,
        onSpeaker: liveOnSpeaker,
        agentSpeaking: () => liveSpeaking,
        onSpeechStart: () => liveStatus("hearing"),
        onBarge: () => { liveBargeNote(); liveHush(); liveStatus("hearing"); },
        onSpeechEnd: () => { liveMark("end"); liveStatus("thinking"); },
        onLevel: (level, over) => liveMeter(level, over),
        onFinal: (text, language, languageProbability) => {
          liveEmpties = 0;
          liveLang = liveNextLang(liveLang, language, languageProbability, liveAutoLang);
          liveHeard(text);
        },
        onEmpty: liveMissed,
        onFail: liveOnFail,
        onRetry: () => liveStatus("retrying"),
        onError: liveOnListenError,
      });

  if (!(await liveListener.start())) {
    liveListener = null;
    liveOn = false;
    return false;
  }
  liveStatus("listening");
  return true;
}

function liveStop() {
  liveOn = false;
  clearTimeout(liveSettle);
  liveHush();
  liveSpeaker = null;
  if (liveListener) { liveListener.stop(); liveListener = null; }
  liveSaid = "";
  liveCaption("");
  liveStatus("off");
  if (liveWakeWord) standbyStart();
}

async function standbyStart() {
  if (liveOn || !liveWakeWord || standbyListener) return;
  if (typeof vgLoad === "function") await vgLoad();
  if (liveOn || !liveWakeWord || standbyListener) return;
  const browser = dictSupported() && !(typeof VG !== "undefined" && VG.on);
  let whisperOk = false;
  if (!browser) {
    const status = await micSupported();
    whisperOk = !!status.available;
  }
  if (!browser && !whisperOk) {
    bubble("system", "Wake word needs either this browser's built-in speech "
                   + "recognition or local whisper set up; neither is "
                   + "available right now.");
    liveWakeWord = false;
    savePref("wakeWord", false);
    return;
  }
  const onHeard = (text) => {
    if (!text || !wakeWordHeard(text, liveWakePhrase)) return;
    standbySuppressRestart = true;
    standbyStop();
    liveToggle().finally(() => { standbySuppressRestart = false; });
  };
  const listener = browser
    ? createBrowserListener({
        lang: navigator.language || "en-US",
        onText: ({ final, interim }) => onHeard(final || interim),
        onError: () => {},
        onEnd: () => {
          standbyListener = null;
          if (!standbySuppressRestart && liveWakeWord && !liveOn) standbyStart();
        },
      })
    : createWhisperListener({
        cfg: { silence_ms: 700, min_utterance_ms: 350, max_utterance_ms: 30000,
               barge_ms: 200, noise_floor: 0.014 },
        language: () => "",
        verify: () => VG.on,
        onSpeaker: (sp) => {
          const d = vgDecide(sp, Date.now(), true);
          if (d.owner) vgNote(Date.now());
          return d.accept;
        },
        agentSpeaking: () => false,
        onFinal: (text) => onHeard(text),
        onEmpty: () => {},
        onFail: () => {},
        onError: () => {},
        onLevel: () => {},
      });
  standbyListener = listener;
  if (!(await listener.start())) standbyListener = null;
}

function standbyStop() {
  if (!standbyListener) return;
  try { standbyListener.stop(); } catch { }
  standbyListener = null;
}

function liveWakeWordToggle(on, phrase) {
  liveWakeWord = !!on;
  savePref("wakeWord", liveWakeWord);
  if (typeof phrase === "string" && phrase.trim()) {
    liveWakePhrase = phrase.trim();
    savePref("wakePhrase", liveWakePhrase);
  }
  if (liveWakeWord && !liveOn) standbyStart();
  else standbyStop();
}

const LIVE_WORDS = {
  off: "",
  listening: "Listening",
  hearing: "Hearing you…",
  thinking: "Sending…",
  working: "Working…",
  speaking: "Speaking — talk over it to interrupt",
  missed: "Didn't catch that — still listening",
  retrying: "Speech model is slow — trying again",
  other: "That was not your voice — ignoring it",
};

function liveOnSpeaker(sp) {
  const now = Date.now();
  const d = vgDecide(sp, now);
  if (d.owner) vgNote(now);
  if (!d.accept) {
    liveStatus("other");
    setTimeout(() => {
      const bar = $("livebar");
      if (liveOn && bar && bar.dataset.state === "other") {
        liveStatus(liveBusy ? "working" : "listening");
      }
    }, 1600);
  }
  return d.accept;
}

function liveHoldStart() {
  if (!liveOn || !livePttOn) return;
  liveHush();
  liveStatus("hearing");
  if (liveListener && liveListener.holdStart) liveListener.holdStart();
}

function liveHoldEnd() {
  if (!liveOn || !livePttOn) return;
  if (liveListener && liveListener.holdEnd) liveListener.holdEnd();
  liveStatus(liveBusy ? "working" : "listening");
}

function livePttToggle(on) {
  livePttOn = !!on;
  savePref("pushToTalk", livePttOn);
  if (liveOn) liveStatus(liveSpeaking ? "speaking" : "listening");
}

function liveAutoLangToggle(on) {
  liveAutoLang = !!on;
  savePref("autoLang", liveAutoLang);
}

let liveEmpties = 0;

function liveStatus(state) {
  const bar = $("livebar");
  const txt = $("livetext");
  if (!bar) return;
  bar.dataset.state = state;
  if (txt) {
    txt.textContent = (state === "listening" && livePttOn)
      ? "Hold Alt to talk"
      : (state === "listening" && typeof VG !== "undefined" && VG.on) ? "Listening — only answering you"
      : (LIVE_WORDS[state] || "");
  }
  bar.hidden = state === "off";
}

function liveMeter(level, over) {
  const m = $("livemeter");
  if (!m) return;
  const fill = Math.max(0, Math.min(1, level));
  const bar = m.firstElementChild;
  if (bar) bar.style.width = (fill * 100).toFixed(0) + "%";
  m.dataset.over = over ? "1" : "0";
  m.title = "voice " + (fill * 100).toFixed(0) + "%";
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
    const how = liveListener && liveListener.engine === "browser"
      ? "" : " (this browser has no built-in speech recognition, so whisper on this machine is listening)";
    bubble("system", "Live mode is on. Just talk — I'll send when you stop, "
                   + "say what's happening while the team works, and you can "
                   + "talk over me to cut in" + how + "."
                   + ((typeof VG !== "undefined" && VG.on)
                     ? " Voice ID is on: only your voice is read."
                     : " Voice ID is off, so anyone can talk to me (account menu, Voice ID…)."));
  }
}
