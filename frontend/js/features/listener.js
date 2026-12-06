const VAD_BASE = "/static/vendor/vad/";
const listenerLocal = {};
let vadLib = null;

function speechWords(text) {
  return String(text == null ? "" : text).toLowerCase()
    .replace(/[^\p{L}\p{N}\s']/gu, " ").split(/\s+/).filter(Boolean);
}

function wakeWordHeard(text, phrase) {
  const words = speechWords(text);
  const need = speechWords(phrase);
  if (!need.length) return false;
  for (let i = 0; i + need.length <= words.length; i++) {
    let ok = true;
    for (let j = 0; j < need.length; j++) {
      if (words[i + j] !== need[j]) { ok = false; break; }
    }
    if (ok) return true;
  }
  return false;
}

function echoLikely(heard, spoken, share = 0.6) {
  const h = speechWords(heard);
  if (h.length < 2) return false;
  const bag = new Set(speechWords(spoken));
  if (!bag.size) return false;
  let hit = 0;
  for (const w of h) if (bag.has(w)) hit++;
  return hit / h.length >= share;
}

function wavBytes(samples, rate = 16000) {
  const n = samples.length;
  const buf = new ArrayBuffer(44 + n * 2);
  const v = new DataView(buf);
  const tag = (at, s) => { for (let i = 0; i < s.length; i++) v.setUint8(at + i, s.charCodeAt(i)); };
  tag(0, "RIFF"); v.setUint32(4, 36 + n * 2, true); tag(8, "WAVE");
  tag(12, "fmt "); v.setUint32(16, 16, true); v.setUint16(20, 1, true);
  v.setUint16(22, 1, true); v.setUint32(24, rate, true);
  v.setUint32(28, rate * 2, true); v.setUint16(32, 2, true);
  v.setUint16(34, 16, true); tag(36, "data"); v.setUint32(40, n * 2, true);
  let at = 44;
  for (let i = 0; i < n; i++, at += 2) {
    const s = Math.max(-1, Math.min(1, samples[i]));
    v.setInt16(at, s < 0 ? s * 0x8000 : s * 0x7fff, true);
  }
  return buf;
}

function loadScript(src) {
  return new Promise((resolve, reject) => {
    const s = document.createElement("script");
    s.src = src;
    s.onload = () => resolve();
    s.onerror = () => reject(new Error("could not load " + src));
    document.head.appendChild(s);
  });
}

function vadLoad() {
  if (!vadLib) {
    vadLib = (async () => {
      try {
        await loadScript(VAD_BASE + "ort.min.js");
        if (window.ort && window.ort.env && window.ort.env.wasm) {
          window.ort.env.wasm.numThreads = 1;
          // Only the .jsep build is vendored; without this the runtime asks
          // for ort-wasm-simd-threaded.mjs, gets a 404 and the VAD never starts.
          window.ort.env.wasm.wasmPaths = {
            mjs: VAD_BASE + "ort-wasm-simd-threaded.jsep.mjs",
            wasm: VAD_BASE + "ort-wasm-simd-threaded.jsep.wasm",
          };
        }
        await loadScript(VAD_BASE + "bundle.min.js");
        return window.vad && window.vad.MicVAD ? window.vad : null;
      } catch { return null; }
    })();
  }
  return vadLib;
}

async function listenerOnDevice(lang) {
  if (lang in listenerLocal) return listenerLocal[lang];
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  let ok = false;
  if (SR && typeof SR.available === "function") {
    try {
      const state = await SR.available({ langs: [lang], processLocally: true });
      if (state === "available") ok = true;
      else if (state !== "unavailable" && typeof SR.install === "function") {
        ok = await SR.install({ langs: [lang], processLocally: true });
      }
    } catch { ok = false; }
  }
  listenerLocal[lang] = ok;
  return ok;
}

function createBrowserListener(h) {
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  const cfg = h.cfg || {};
  let rec = null, on = false, again = false;
  let committed = "", sessionFinal = "", interim = "", skip = 0, seen = 0;
  const self = { engine: "browser", local: false };

  const emit = () => h.onText && h.onText({ final: committed + sessionFinal, interim });

  self.holdStart = async function () {
    if (!SR) { if (h.onError) h.onError("no-mic"); return; }
    if (rec) { try { rec.stop(); } catch { } }
    committed = sessionFinal = interim = ""; skip = seen = 0;
    self.local = await listenerOnDevice(h.lang || "en-US");
    rec = new SR();
    rec.lang = h.lang || "en-US";
    rec.continuous = true;
    rec.interimResults = true;
    rec.maxAlternatives = 1;
    if (self.local) { try { rec.processLocally = true; } catch { } }
    rec.onresult = (e) => {
      let settled = "", live = "";
      for (let i = 0; i < e.results.length; i++) {
        const r = e.results[i];
        if (r.isFinal) settled += r[0].transcript + " ";
        else live += r[0].transcript;
      }
      sessionFinal = settled;
      interim = live;
    };
    rec.onerror = (e) => {
      if (e.error === "no-speech" || e.error === "aborted") return;
      if (h.onError) h.onError(e.error);
    };
    rec.onend = () => {};
    try { rec.start(); on = true; }
    catch { if (h.onError) h.onError("no-mic"); }
  };

  self.holdEnd = function () {
    if (!rec) return;
    if (interim) { sessionFinal += interim; interim = ""; }
    try { rec.stop(); } catch { }
    rec = null;
    on = false;
    emit();
  };

  self.start = async function () {
    if (cfg.capture === "ptt") return !!SR;
    if (!SR) return false;
    const lang = h.lang || "en-US";
    self.local = await listenerOnDevice(lang);
    committed = sessionFinal = interim = "";
    skip = seen = 0;

    rec = new SR();
    rec.lang = lang;
    rec.continuous = true;
    rec.interimResults = true;
    rec.maxAlternatives = 1;
    if (self.local) {
      try { rec.processLocally = true; } catch { }
    }

    rec.onresult = (e) => {
      let settled = "", live = "";
      seen = e.results.length;
      for (let i = skip; i < e.results.length; i++) {
        const r = e.results[i];
        if (r.isFinal) settled += r[0].transcript + " ";
        else live += r[0].transcript;
      }
      sessionFinal = settled;
      interim = live;
      emit();
    };

    rec.onerror = (e) => {
      if (e.error === "no-speech" || e.error === "aborted") return;
      again = false;
      if (h.onError) h.onError(e.error);
    };

    rec.onend = () => {
      if (on && again) {
        if (interim) { sessionFinal += interim; interim = ""; }
        emit();
        committed += sessionFinal;
        sessionFinal = "";
        skip = seen = 0;
        try { rec.start(); return; } catch { }
      }
      on = false;
      if (h.onEnd) h.onEnd();
    };

    try { rec.start(); } catch { return false; }
    on = true;
    again = true;
    return true;
  };

  self.take = function () {
    const out = committed + sessionFinal;
    committed = sessionFinal = interim = "";
    skip = seen;
    return out;
  };

  self.discard = function () { self.take(); };

  self.stop = function () {
    again = false;
    on = false;
    if (rec) { try { rec.stop(); } catch { } }
  };

  return self;
}

// Send one clip to whisper. A slow or failed request is tried again (the
// speech is never dropped on the first hiccup); a refusal the server meant
// (4xx) is not retried. `o.onRetry(n)` lets the screen say it is trying again.
async function listenerTranscribe(blob, name, lang, verify, o = {}) {
  const tries = o.retries == null ? 2 : o.retries;
  const limit = o.timeout_ms || 45000;
  let last = null;
  for (let attempt = 0; attempt <= tries; attempt++) {
    const body = new FormData();
    body.append("clip", blob, name);
    if (lang) body.append("language", lang);
    if (verify) body.append("verify", "1");
    const ctl = typeof AbortController === "function" ? new AbortController() : null;
    const timer = ctl ? setTimeout(() => ctl.abort(), limit) : 0;
    try {
      const res = await api("/api/voice", { method: "POST", body,
                                            ...(ctl ? { signal: ctl.signal } : {}) });
      return await res.json();
    } catch (e) {
      last = e;
      const aborted = e && e.name === "AbortError";
      if (aborted) e.reason = "timeout";
      else if (e && e.status) e.reason = e.status >= 500 ? "server" : "refused";
      else e.reason = "network";
      if (e.reason === "refused" || attempt === tries) break;
      if (o.onRetry) o.onRetry(attempt + 1, e.reason);
      await new Promise((r) => setTimeout(r, o.wait_ms == null ? 400 * (attempt + 1) : o.wait_ms));
    } finally {
      if (timer) clearTimeout(timer);
    }
  }
  throw last;
}

// How long to wait in total after the last word, given the end-of-turn model's verdict.
function turnWait(v, cfg) {
  if (!v || !v.state) return null;
  if (v.state === "unsure") return cfg.slow_ms || 1300;
  if (v.state === "done" && cfg.turn_mode === "full") return cfg.fast_ms || 400;
  return null;
}

// Speculative end of turn. The VAD closes a segment after `early_ms` of
// silence and the clip goes to whisper straight away; the turn is only
// confirmed after `confirm_ms` of silence. If the person starts talking again
// in between, the early result is thrown away and the two pieces of audio
// are joined, so a pause in the middle of a sentence is not cut off.
function createEndpointHold(o) {
  const set = o.setTimer || setTimeout, clear = o.clearTimer || clearTimeout;
  let pending = null, carry = null;
  const join = (a, b) => {
    if (!a) return b;
    const out = new Float32Array(a.length + b.length);
    out.set(a, 0); out.set(b, a.length);
    return out;
  };
  const self = {
    resumed() {
      if (!pending) return false;
      clear(pending.timer);
      carry = pending.audio;
      pending = null;
      return true;
    },
    ended(audio) {
      const whole = join(carry, audio);
      carry = null;
      if (pending) clear(pending.timer);
      const job = { audio: whole, result: o.transcribe(whole), at: (o.now || Date.now)() };
      job.result.catch(() => {});
      const fire = () => {
        if (pending !== job) return;
        pending = null;
        o.confirm(job.result);
      };
      job.timer = set(fire, Math.max(0, o.confirm_ms - o.early_ms));
      pending = job;
      // The end-of-turn model answers in about 50 ms, long before whisper. A
      // finished-sounding sentence can be confirmed sooner, an unfinished one
      // waits longer; either way speech that resumes still cancels the guess.
      if (o.decide) {
        Promise.resolve(o.decide(whole)).then((total) => {
          if (pending !== job || !total) return;
          clear(job.timer);
          const waited = (o.now || Date.now)() - job.at;
          job.timer = set(fire, Math.max(0, total - o.early_ms - waited));
        }).catch(() => {});
      }
    },
    waiting() { return !!pending; },
  };
  return self;
}

function createWhisperListener(h) {
  const cfg = h.cfg;
  let vad = null, ctx = null, stream = null, raf = 0, rec = null, chunks = [];
  let turn = { phase: "idle", loudSince: null, quietSince: null, startedAt: 0 };
  const self = { engine: "whisper", mode: "" };

  const send = (blob, name) => listenerTranscribe(
    blob, name, h.language && h.language(), !!(h.verify && h.verify()),
    { onRetry: (n, why) => { if (h.onRetry) h.onRetry(n, why); } });

  const deliver = async (blob, name, early) => {
    let out;
    try { out = await (early || send(blob, name)); }
    catch (e) { if (h.onFail) h.onFail((e && e.reason) || "network"); return; }
    if (out.speaker && h.onSpeaker && !h.onSpeaker(out.speaker)) return;
    if (!out.text) { if (h.onEmpty) h.onEmpty(); return; }
    h.onFinal(out.text, out.language || "", out.language_probability || 0);
  };

  self._deliver = deliver;

  async function startVad(lib) {
    let bargeRun = 0, startedTalking = false, barged = false;
    const speculative = cfg.early_ms > 0 && cfg.early_ms < cfg.silence_ms;
    const hold = speculative ? createEndpointHold({
      early_ms: cfg.early_ms, confirm_ms: cfg.silence_ms,
      transcribe: (audio) => send(new Blob([wavBytes(audio)], { type: "audio/wav" }), "clip.wav"),
      decide: cfg.turn_mode && cfg.turn_mode !== "off" ? async (audio) => {
        try {
          const body = new FormData();
          body.append("clip", new Blob([wavBytes(audio)], { type: "audio/wav" }), "clip.wav");
          const v = await (await api("/api/voice/turn", { method: "POST", body })).json();
          return turnWait(v, cfg);
        } catch { return null; }
      } : null,
      confirm: (result) => {
        if (h.onSpeechEnd) h.onSpeechEnd();
        deliver(null, "", result);
      },
    }) : null;
    vad = await lib.MicVAD.new({
      model: "v5",
      baseAssetPath: VAD_BASE,
      onnxWASMBasePath: VAD_BASE,
      // Runs after the library sets its own wasm path, so this one wins.
      ortConfig: (ort) => {
        ort.env.logLevel = "error";
        ort.env.wasm.numThreads = 1;
        ort.env.wasm.wasmPaths = {
          mjs: VAD_BASE + "ort-wasm-simd-threaded.jsep.mjs",
          wasm: VAD_BASE + "ort-wasm-simd-threaded.jsep.wasm",
        };
      },
      startOnLoad: false,
      positiveSpeechThreshold: 0.5,
      negativeSpeechThreshold: 0.35,
      redemptionMs: speculative ? cfg.early_ms : cfg.silence_ms,
      minSpeechMs: cfg.min_utterance_ms,
      preSpeechPadMs: 300,
      getStream: async () => {
        const st = await navigator.mediaDevices.getUserMedia({
          audio: { channelCount: 1, echoCancellation: true,
                   noiseSuppression: true, autoGainControl: true },
        });
        // Unplugged or taken by another app: say so instead of listening to nothing.
        for (const t of st.getAudioTracks()) {
          t.addEventListener("ended", () => { if (h.onError) h.onError("mic-lost"); });
        }
        return st;
      },
      onSpeechStart: () => {
        startedTalking = !!(h.agentSpeaking && h.agentSpeaking());
        barged = false;
        if (hold && hold.resumed()) return;
        if (!startedTalking && h.onSpeechStart) h.onSpeechStart();
      },
      onFrameProcessed: (p) => {
        const strong = p.isSpeech >= 0.6;
        if (h.onLevel) h.onLevel(p.isSpeech, p.isSpeech >= 0.5);
        if (h.agentSpeaking && h.agentSpeaking()) {
          bargeRun = strong ? bargeRun + 32 : 0;
          if (bargeRun >= cfg.barge_ms && !barged) {
            barged = true;
            if (h.onBarge) h.onBarge();
          }
        } else {
          bargeRun = 0;
        }
      },
      onVADMisfire: () => { startedTalking = false; },
      onSpeechEnd: (audio) => {
        if (startedTalking && !barged) { startedTalking = false; return; }
        startedTalking = false;
        if (hold) { hold.ended(audio); return; }
        if (h.onSpeechEnd) h.onSpeechEnd();
        deliver(new Blob([wavBytes(audio)], { type: "audio/wav" }), "clip.wav");
      },
    });
    await vad.start();
    self.mode = "vad";
  }

  async function startRms() {
    stream = await navigator.mediaDevices.getUserMedia({
      audio: { echoCancellation: true, noiseSuppression: true,
               autoGainControl: true },
    });
    const Ctx = window.AudioContext || window.webkitAudioContext;
    ctx = new Ctx();
    const analyser = ctx.createAnalyser();
    analyser.fftSize = 1024;
    ctx.createMediaStreamSource(stream).connect(analyser);
    const buf = new Uint8Array(analyser.frequencyBinCount);

    const open = () => {
      if (rec && rec.state === "recording") return;
      chunks = [];
      try { rec = new MediaRecorder(stream); } catch { rec = null; return; }
      rec.ondataavailable = (e) => { if (e.data.size) chunks.push(e.data); };
      rec.onstop = () => {
        const r = rec;
        rec = null;
        if (!r || !r.keep || !chunks.length) return;
        const blob = new Blob(chunks, { type: r.mimeType || "audio/webm" });
        chunks = [];
        deliver(blob, "clip." + ((r.mimeType || "").includes("mp4") ? "mp4" : "webm"));
      };
      rec.start();
    };
    const close = (keep) => {
      if (!rec || rec.state !== "recording") return;
      rec.keep = keep;
      rec.stop();
      if (keep && h.onSpeechEnd) h.onSpeechEnd();
    };

    const tick = () => {
      analyser.getByteTimeDomainData(buf);
      const level = frameLevel(buf);
      const loud = level >= cfg.noise_floor;
      if (h.onLevel) h.onLevel(level / (cfg.noise_floor * 5), loud);
      const { state, emit } = stepTurn(
        turn, { loud, now: Date.now(),
                agentSpeaking: !!(h.agentSpeaking && h.agentSpeaking()) }, cfg);
      turn = state;
      if (emit === "barge") { if (h.onBarge) h.onBarge(); open(); }
      else if (emit === "open") { if (h.onSpeechStart) h.onSpeechStart(); open(); }
      else if (emit === "close") close(true);
      else if (emit === "discard") close(false);
      raf = requestAnimationFrame(tick);
    };
    tick();
    self.mode = "volume";
  }

  async function startPtt() {
    stream = await navigator.mediaDevices.getUserMedia({
      audio: { echoCancellation: true, noiseSuppression: true,
               autoGainControl: true },
    });
    const Ctx = window.AudioContext || window.webkitAudioContext;
    ctx = new Ctx();
    const analyser = ctx.createAnalyser();
    analyser.fftSize = 1024;
    ctx.createMediaStreamSource(stream).connect(analyser);
    const buf = new Uint8Array(analyser.frequencyBinCount);

    const open = () => {
      if (rec && rec.state === "recording") return;
      chunks = [];
      try { rec = new MediaRecorder(stream); } catch { rec = null; return; }
      rec.ondataavailable = (e) => { if (e.data.size) chunks.push(e.data); };
      rec.onstop = () => {
        const r = rec;
        rec = null;
        if (!r || !r.keep || !chunks.length) return;
        const blob = new Blob(chunks, { type: r.mimeType || "audio/webm" });
        chunks = [];
        deliver(blob, "clip." + ((r.mimeType || "").includes("mp4") ? "mp4" : "webm"));
      };
      rec.start();
    };
    const close = (keep) => {
      if (!rec || rec.state !== "recording") return;
      rec.keep = keep;
      rec.stop();
    };

    const tick = () => {
      analyser.getByteTimeDomainData(buf);
      const level = frameLevel(buf);
      if (h.onLevel) h.onLevel(level / (cfg.noise_floor * 5),
                               !!(rec && rec.state === "recording"));
      raf = requestAnimationFrame(tick);
    };
    tick();

    self.holdStart = () => { if (h.onSpeechStart) h.onSpeechStart(); open(); };
    self.holdEnd = () => { close(true); if (h.onSpeechEnd) h.onSpeechEnd(); };
    self.mode = "ptt";
  }

  self.holdStart = () => {};
  self.holdEnd = () => {};

  self.start = async function () {
    if (cfg.capture === "ptt") {
      try { await startPtt(); return true; }
      catch (e) {
        if (h.onError) h.onError(e && e.name === "NotAllowedError" ? "not-allowed" : "no-mic");
        return false;
      }
    }
    const lib = await vadLoad();
    if (lib) {
      try { await startVad(lib); return true; }
      catch { vad = null; }
    }
    try { await startRms(); return true; }
    catch (e) {
      if (h.onError) h.onError(e && e.name === "NotAllowedError" ? "not-allowed" : "no-mic");
      return false;
    }
  };

  self.stop = function () {
    if (vad) { try { vad.destroy(); } catch { } vad = null; }
    if (raf) cancelAnimationFrame(raf);
    raf = 0;
    if (rec && rec.state === "recording") { rec.keep = false; try { rec.stop(); } catch { } }
    rec = null;
    if (stream) { stream.getTracks().forEach(t => t.stop()); stream = null; }
    if (ctx) { try { ctx.close(); } catch { } ctx = null; }
  };

  return self;
}

function createBrowserSpeaker(opts = {}) {
  const self = {};
  self.speak = function (text, lang) {
    if (typeof speechSynthesis === "undefined") return null;
    const u = new SpeechSynthesisUtterance(text);
    if (lang) u.lang = lang.length === 2 ? lang + "-" + lang.toUpperCase() : lang;
    u.rate = (opts.rate || 1.0) * 1.03;
    speechSynthesis.speak(u);
    return u;
  };
  self.stop = function () {
    try { if (typeof speechSynthesis !== "undefined") speechSynthesis.cancel(); }
    catch { }
  };
  self.setRate = function (r) { opts.rate = r; };
  return self;
}

function createPiperSpeaker(opts = {}) {
  const self = {};
  let ctx = null;
  let current = null;
  let cache = new Map();
  const CACHE_MAX = 4;

  const audioCtx = () => {
    if (!ctx) {
      const Ctx = window.AudioContext || window.webkitAudioContext;
      ctx = new Ctx();
    }
    return ctx;
  };

  async function fetchAudio(text, lang) {
    const res = await fetch("/api/voice/speak", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        text, language: lang || "", rate: opts.rate || 1.0,
      }),
    });
    if (!res.ok) throw new Error("tts request failed (" + res.status + ")");
    const bytes = await res.arrayBuffer();
    return await audioCtx().decodeAudioData(bytes.slice(0));
  }

  // Start synthesising a sentence before it is its turn, so the gap
  // between two sentences is not the time the server needs to speak one.
  self.prefetch = function (text, lang) {
    const key = (lang || "") + "|" + (opts.rate || 1.0) + "|" + text;
    if (cache.has(key)) return;
    if (cache.size >= CACHE_MAX) cache.delete(cache.keys().next().value);
    const p = fetchAudio(text, lang);
    p.catch(() => { cache.delete(key); });
    cache.set(key, p);
  };

  self.speak = function (text, lang) {
    const handle = { onend: null, onerror: null };
    let stopped = false;
    let node = null;
    handle._stop = () => {
      stopped = true;
      if (node) { try { node.stop(); } catch { } node = null; }
    };
    current = handle;

    (async () => {
      const key = (lang || "") + "|" + (opts.rate || 1.0) + "|" + text;
      let pending = cache.get(key);
      if (pending) cache.delete(key);
      else pending = fetchAudio(text, lang);
      let buf;
      try { buf = await pending; }
      catch (e) {
        if (!stopped && handle.onerror) handle.onerror(e);
        return;
      }
      if (stopped) return;

      node = audioCtx().createBufferSource();
      node.buffer = buf;
      node.connect(audioCtx().destination);
      node.onended = () => {
        node = null;
        if (!stopped && handle.onend) handle.onend();
      };
      node.start();
      if (handle.onstart) handle.onstart();
    })();

    return handle;
  };

  self.stop = function () {
    if (current) current._stop();
    current = null;
    cache = new Map();
  };

  self.setRate = function (r) { opts.rate = r; cache = new Map(); };

  return self;
}
