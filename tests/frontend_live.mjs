import fs from "node:fs";
import { JSDOM } from "jsdom";

const ROOT = process.argv[2] || "frontend";
let pass = 0, fail = 0;

function check(what, got, want) {
  const ok = JSON.stringify(got) === JSON.stringify(want);
  if (ok) { pass++; console.log(`  [PASS] ${what}`); }
  else { fail++; console.log(`  [FAIL] ${what}\n         want ${JSON.stringify(want)}\n          got ${JSON.stringify(got)}`); }
}

const dom = new JSDOM("<!doctype html><div id=livebar hidden></div>",
                      { url: "http://localhost", runScripts: "dangerously" });
const { window } = dom;

function inject(code) {
  const el = window.document.createElement("script");
  el.textContent = code;
  window.document.body.appendChild(el);
}
function ev(expr) {
  inject("window.__v = (" + expr + ")");
  return window.__v;
}

window.$ = (id) => window.document.getElementById(id);

window.api = async () => ({ json: async () => ({ text: "" }) });
window.prefs = () => (window.__prefs || {});
window.savePref = (k, v) => { window.__prefs = Object.assign(window.__prefs || {}, { [k]: v }); };
inject(fs.readFileSync(ROOT + "/js/features/listener.js", "utf8"));
const src = fs.readFileSync(ROOT + "/js/features/live.js", "utf8");
inject(src);
const { voiceBargeStats, splitForSpeech, stepTurn, frameLevel, liveNarrate, liveFiles,
        liveLangConfident, liveLangForRequest, liveNextLang } = window;

const CFG = { speech_ms: 120, silence_ms: 700, min_utterance_ms: 350,
              max_utterance_ms: 30000, barge_ms: 320, noise_floor: 0.014 };

console.log("\n=== barge-in log ===");
check("empty log has no false rate", voiceBargeStats([]).false_rate, 0);
check("echo and nothing count as false, real does not",
  voiceBargeStats([{result:"real"},{result:"echo"},{result:"nothing"},{result:"real"}]).false_rate, 50);
check("unresolved barges are listed apart",
  voiceBargeStats([{result:""},{result:"real"}]).unresolved, 1);

console.log("\n=== splitting a reply for speech ===");

check("a plain sentence is one chunk",
  splitForSpeech("The workbook is ready."), ["The workbook is ready."]);
check("two sentences are two chunks",
  splitForSpeech("It is done. Four claims were honoured."),
  ["It is done.", "Four claims were honoured."]);
check("empty text says nothing", splitForSpeech(""), []);
{
  const long = "When the quarterly numbers come back from the finance agent, I will compare them with last year and tell you which regions are behind plan, and then list the three biggest risks.";
  const parts = splitForSpeech(long);
  check("a long opening sentence is cut at a comma so audio starts sooner",
    [parts.length, parts[0].length <= 140, parts[0].endsWith(",")], [2, true, true]);
  check("nothing is lost by the cut", parts.join(" "), long);
  check("a short opening sentence is left alone",
    splitForSpeech("Yes, that is done, and the file is ready for you.").length, 1);
  check("no comma near the start means no cut",
    splitForSpeech("A".repeat(60) + " " + "b".repeat(100) + ", end").length, 1);
}
check("null says nothing", splitForSpeech(null), []);

check("a filename is not a sentence end",
  splitForSpeech("I wrote returns_analysis.md for you."),
  ["I wrote returns_analysis.md for you."]);
check("a decimal is not a sentence end",
  splitForSpeech("The highest rate is 6.0% this quarter."),
  ["The highest rate is 6.0% this quarter."]);
check("an abbreviation is not a sentence end",
  splitForSpeech("Several products, e.g. AM-2200, were returned."),
  ["Several products, e.g. AM-2200, were returned."]);
check("an initial is not a sentence end",
  splitForSpeech("Owner is S. Mansour and the date holds."),
  ["Owner is S. Mansour and the date holds."]);
check("a question still ends a sentence",
  splitForSpeech("Is that right? It looks right."),
  ["Is that right?", "It looks right."]);
check("an Arabic question mark ends a sentence",
  splitForSpeech("هل هذا صحيح؟ نعم"),
  ["هل هذا صحيح؟", "نعم"]);

const long = "a ".repeat(200) + "end; " + "b ".repeat(100) + "done.";
const chunks = splitForSpeech(long);
check("a very long sentence is broken up", chunks.length > 1, true);
check("and every piece is speakable",
  chunks.every(c => c.length <= 240), true);
check("nothing is lost in the breaking",
  chunks.join(" ").replace(/\s+/g, " ").trim(),
  long.replace(/\s+/g, " ").trim());

console.log("\n=== when a turn opens and closes ===");

function run(script, { agentSpeaking = false } = {}) {
  let state = { phase: "idle", loudSince: null, quietSince: null, startedAt: 0 };
  let now = 0;
  const emitted = [];
  let speaking = agentSpeaking;
  for (const [loud, ms] of script) {
    for (let t = 0; t < ms; t += 20) {
      now += 20;
      const r = stepTurn(state, { loud, now, agentSpeaking: speaking }, CFG);
      state = r.state;
      if (r.emit) {
        emitted.push(r.emit);
        if (r.emit === "barge") speaking = false;
      }
    }
  }
  return emitted;
}

check("silence alone opens nothing", run([[false, 3000]]), []);
check("a 20ms tick does not open a turn", run([[true, 20], [false, 2000]]), []);
check("sustained speech then silence is one turn",
  run([[true, 1000], [false, 1000]]), ["open", "close"]);
check("a pause mid-sentence does not end the turn",
  run([[true, 600], [false, 400], [true, 600], [false, 1000]]),
  ["open", "close"]);
check("too brief to be a sentence is thrown away",
  run([[true, 200], [false, 1000]]), ["open", "discard"]);
check("two turns in a row",
  run([[true, 800], [false, 900], [true, 800], [false, 900]]),
  ["open", "close", "open", "close"]);

console.log("\n=== talking over the agent ===");

check("a cough does not interrupt",
  run([[true, 200], [false, 2000]], { agentSpeaking: true }), []);
check("but a sentence does",
  run([[true, 600], [false, 1000]], { agentSpeaking: true }),
  ["barge", "close"]);
check("the same speech would have opened a normal turn",
  run([[true, 200], [false, 1000]])[0], "open");

console.log("\n=== reading a frame ===");
const flat = new Uint8Array(64).fill(128);
const noisy = Uint8Array.from({ length: 64 }, (_, i) => i % 2 ? 180 : 76);
check("silence reads as zero", frameLevel(flat), 0);
check("speech clears the floor", frameLevel(noisy) > CFG.noise_floor, true);
check("an empty buffer is not a crash", frameLevel(new Uint8Array(0)), 0);
check("no buffer at all is not a crash", frameLevel(null), 0);

console.log("\n=== which events are worth hearing ===");
check("a grant is seen, not heard",
  liveNarrate({ kind: "tool_grant", agent: "w", text: "file" }), "");
check("a plan is seen, not heard",
  liveNarrate({ kind: "plan", agent: "supervisor", text: "a | b" }), "");
check("an agent finishing is heard",
  liveNarrate({ kind: "agent_result", agent: "returns_analyst",
                text: "Done. Highest is AM-2200." }),
  "returns analyst finished. Done.");
check("the slug is read as words",
  liveNarrate({ kind: "agent_result", agent: "brief_writer", text: "" }),
  "brief writer finished.");
check("the count is the news about parallelism",
  liveNarrate({ kind: "parallel", agent: "supervisor",
                text: "3 agents working at once: a, b, c" }),
  "3 agents are working at once.");
check("one file is named",
  liveFiles("wrote", ["a.md"]), "wrote a.md.");
check("two files are named",
  liveFiles("wrote", ["a.md", "b.md"]), "wrote a.md and b.md.");
check("a list of files is counted, not read out",
  liveFiles("wrote", ["a.md", "b.md", "c.md", "d.md"]), "wrote 4 files.");
check("the final answer is said in full",
  liveNarrate({ kind: "final", agent: "supervisor", text: "All done here." }),
  "All done here.");

console.log("\n=== dictation into the composer ===");

const box = window.document.createElement("textarea");
box.id = "input";
window.document.body.appendChild(box);

class FakeRecognition {
  constructor() { this.started = false; FakeRecognition.last = this; }
  start() { this.started = true; }
  stop() { this.started = false; if (this.onend) this.onend(); }
  feed(chunks) { this.onresult({ resultIndex: 0, results: chunks }); }
}
window.SpeechRecognition = FakeRecognition;
window.bubble = () => {};
window.micLabel = () => {};
window.voiceReady = { live: { lang: "en-US" } };

inject(fs.readFileSync(ROOT + "/js/features/dictation.js", "utf8"));

check("the browser engine is detected", window.dictSupported(), true);

await window.dictStart();
const rec = FakeRecognition.last;
check("recognition is asked for interim results", rec.interimResults, true);
check("and keeps listening between sentences", rec.continuous, true);

const r = (t, fin) => Object.assign([{ transcript: t }], { isFinal: fin });
rec.feed([r("hello", false)]);
check("a partial word lands in the box as you speak", box.value, "hello");
rec.feed([r("hello there", false)]);
check("and is replaced, not appended, as it firms up",
  box.value, "hello there");
rec.feed([r("hello there.", true)]);
check("a finished phrase is committed", box.value, "hello there. ");
rec.feed([r("hello there.", true), r(" next bit", false)]);
check("the next phrase builds on it", box.value, "hello there. next bit");

window.dictStop();
check("stopping leaves the text in the box", box.value, "hello there. next bit");
check("and the engine is released", rec.started, false);

box.value = "typed already";
await window.dictStart();
FakeRecognition.last.feed([r("and spoken", false)]);
check("dictation never eats what was already typed",
  box.value, "typed already and spoken");
window.dictStop();

console.log("\n=== echo, wav, and the browser listener ===");

const { echoLikely, wavBytes, speechWords, createBrowserListener,
        livePickEngine, wakeWordHeard, liveIsFiller, liveTrailsOff, liveSpeakLang, speechText } = window;

const said = "Quarterly review is ready and the workbook has four sheets.";
check("the agent's own words heard back are echo",
  echoLikely("the workbook has four sheets", said), true);
check("a different sentence is not echo",
  echoLikely("please open the second sheet", said), false);
check("a single word is never judged echo",
  echoLikely("workbook", said), false);
check("nothing spoken means nothing to echo",
  echoLikely("the workbook has four sheets", ""), false);
check("Arabic words are kept as words",
  speechWords("مرحبا، كيف حالك؟"), ["مرحبا", "كيف", "حالك"]);
check("punctuation does not hide an echo",
  echoLikely("Workbook, has: four sheets!", said), true);

const wav = new Uint8Array(wavBytes(new Float32Array([0, 0.5, -0.5, 1, -1])));
const dv = new DataView(wav.buffer);
const tag = (at) => String.fromCharCode(...wav.slice(at, at + 4));
check("a wav starts with RIFF and WAVE", [tag(0), tag(8)], ["RIFF", "WAVE"]);
check("it is 16k mono 16-bit",
  [dv.getUint16(22, true), dv.getUint32(24, true), dv.getUint16(34, true)],
  [1, 16000, 16]);
check("the header and the samples add up", wav.length, 44 + 5 * 2);
check("full scale reaches the rails",
  [dv.getInt16(44 + 6, true), dv.getInt16(44 + 8, true)], [32767, -32768]);

check("auto picks the browser engine when it exists",
  livePickEngine({ engine: "auto" }, false), "browser");
check("auto uses whisper when the server has it", livePickEngine({ engine: "auto" }, true), "whisper");
check("browser can be forced", livePickEngine({ engine: "browser" }, true), "browser");
check("whisper can be forced", livePickEngine({ engine: "whisper" }), "whisper");
check("no setting means auto", livePickEngine(undefined, false), "browser");

check("hmm is a filler", liveIsFiller("Hmm."), true);
check("mm-hmm is a filler", liveIsFiller("Mm-hmm"), true);
check("arabic hesitation is a filler", liveIsFiller("ممم"), true);
check("a real sentence is not", liveIsFiller("hmm, make a plan"), false);
check("trailing um trails off", liveTrailsOff("I want a plan for um"), true);
check("ellipsis trails off", liveTrailsOff("I want a plan for..."), true);
check("a finished sentence does not", liveTrailsOff("Make me a plan."), false);
check("arabic text is spoken in arabic", liveSpeakLang("مرحبا كيف حالك", "en"), "ar");
check("english text beats a stale arabic hint", liveSpeakLang("Hello there", "ar"), "en");
check("emoji and markdown are not read aloud",
  speechText("**Hello!** 😊 See [the docs](http://x.y) and `code`."), "Hello! See the docs and code.");
check("lists lose their bullets", speechText("- one\n- two"), "one two");
const events = [];
const lis = createBrowserListener({ lang: "en-US", onText: (t) => events.push(t) });
await lis.start();
const fr = FakeRecognition.last;
fr.feed([r("open the sheet", true)]);
check("finals are reported", events.at(-1).final, "open the sheet ");
check("take hands back what was said", lis.take(), "open the sheet ");
fr.feed([r("open the sheet", true), r("and save", false)]);
check("what was taken is not reported again",
  [events.at(-1).final, events.at(-1).interim], ["", "and save"]);
fr.feed([r("open the sheet", true), r("and save it", true)]);
check("only the new phrase is kept", lis.take(), "and save it ");
fr.feed([r("open the sheet", true), r("and save it", true), r("echo of agent", true)]);
lis.discard();
fr.feed([r("open the sheet", true), r("and save it", true), r("echo of agent", true),
         r("real words", true)]);
check("a discarded echo does not come back, later speech does",
  lis.take(), "real words ");
fr.onend();
check("a browser that stops listening is restarted", fr.started, true);
lis.stop();

const silentEvents = [];
const silent = createBrowserListener({ lang: "en-US",
  onText: (t) => silentEvents.push(t) });
await silent.start();
const fr2 = FakeRecognition.last;
fr2.feed([r("open the second sheet", false)]);
fr2.onend();
check("a pause that silently ends the session still reports the phrase",
  silentEvents.at(-1), { final: "open the second sheet", interim: "" });
check("and restarts listening rather than going quiet", fr2.started, true);
silent.stop();
check("and stop releases it", fr.started, false);

console.log("\n=== push-to-talk status text ===");
const livetext = window.document.createElement("div");
livetext.id = "livetext";
window.document.body.appendChild(livetext);
inject("livePttOn = false;");
inject("liveStatus('listening')");
check("normal listening shows the plain word",
  ev("$('livetext').textContent"), "Listening");
inject("livePttOn = true;");
inject("liveStatus('listening')");
check("push-to-talk mode shows a hold hint instead",
  ev("$('livetext').textContent"), "Hold Alt to talk");
inject("liveStatus('hearing')");
check("a non-listening state is unaffected by the ptt flag",
  ev("$('livetext').textContent"), "Hearing you\u2026");
inject("livePttOn = false;");

console.log("\n=== auto language: pure decision helpers ===");
check("a high-confidence detection is trusted",
  liveLangConfident(0.6), true);
check("a low-confidence detection is not",
  liveLangConfident(0.59), false);
check("a missing probability is not confident",
  liveLangConfident(undefined), false);

check("auto mode never pins a language on the request",
  liveLangForRequest("ar", true), "~ar");
check("normal mode sends whatever was last detected",
  liveLangForRequest("ar", false), "ar");
check("an empty liveLang in normal mode just means no hint yet",
  liveLangForRequest("", false), "");

check("no detected language keeps the current one",
  liveNextLang("en", "", 0.9, false), "en");
check("normal mode adopts any detected language regardless of confidence",
  liveNextLang("en", "ar", 0.2, false), "ar");
check("auto mode adopts a confident detection",
  liveNextLang("en", "ar", 0.8, true), "ar");
check("auto mode ignores a low-confidence detection and keeps the current language",
  liveNextLang("en", "ar", 0.3, true), "en");
check("auto mode with a low-confidence guess stays blank until a confident one lands",
  liveNextLang("", "fr", 0.4, true), "");

console.log("\n=== live mode decisions ===");

const fake = {
  taken: "", discards: 0,
  take() { const t = this.taken; this.taken = ""; return t; },
  discard() { this.discards++; },
};
inject(`
  liveOn = true; liveCfg = { silence_ms: 5 }; liveListener = null;
  liveStatus = (s) => { window.__status = s; };
  liveBusy = false;
`);
inject("liveListener = window.__fake");
window.__fake = fake;
inject("liveListener = window.__fake");
const submits = [];
const form = window.document.createElement("form");
form.id = "composer";
form.requestSubmit = () => submits.push(box.value);
window.document.body.appendChild(form);

inject('liveSaid = "Quarterly review is ready and the workbook has four sheets."');
inject("liveSpeaking = true; liveQueue = []");
inject("liveOnText({ final: 'the workbook has four sheets ', interim: '' })");
check("the agent's own voice does not interrupt it",
  [ev("liveSpeaking"), fake.discards], [true, 1]);

inject("liveOnText({ final: 'hmm ', interim: '' })");
check("one stray word does not interrupt it", ev("liveSpeaking"), true);

let hushed = 0;
inject("liveHush = () => { window.__hushed = (window.__hushed || 0) + 1; liveSpeaking = false; liveQueue = []; }");
inject("liveOnText({ final: 'stop ', interim: '' })");
check("saying stop cuts the agent off",
  [window.__hushed, ev("liveSpeaking")], [1, false]);
check("and the word stop is not sent as a message", submits.length, 0);

inject("liveSpeaking = true");
inject("liveOnText({ final: 'open the second sheet ', interim: '' })");
check("a real sentence cuts the agent off", window.__hushed, 2);
check("and appears in the ask bar", box.value, "open the second sheet");

fake.taken = "open the second sheet ";
await new Promise(res => setTimeout(res, 40));
check("after a pause it is sent once", submits, ["open the second sheet"]);

inject("liveSaid = 'Quarterly review is ready and the workbook has four sheets.'; liveSaidEnd = Date.now(); liveSpeaking = false");
const before = submits.length;
inject("liveHeard('the workbook has four sheets')");
check("an echo heard just after the agent stops is not sent",
  submits.length, before);

inject("liveSaidEnd = Date.now() - 10000");
inject("liveHeard('the workbook has four sheets')");
check("the same words ten seconds later are the user's own",
  submits.length, before + 1);

console.log("\n=== speakers: browser speechSynthesis vs local piper ===");

class FakeUtterance {
  constructor(text) { this.text = text; this.onend = null; this.onerror = null; }
}
class FakeSynth {
  constructor() { this.spoken = []; this.cancelled = 0; }
  speak(u) { this.spoken.push(u); }
  cancel() { this.cancelled++; }
}
window.SpeechSynthesisUtterance = FakeUtterance;
window.speechSynthesis = new FakeSynth();

const { createBrowserSpeaker, createPiperSpeaker, livePickSpeaker, liveSetRate }
  = window;

const bspeaker = createBrowserSpeaker({ rate: 1.2 });
const bu = bspeaker.speak("hello", "en-US");
check("the browser speaker hands speechSynthesis an utterance",
  window.speechSynthesis.spoken.includes(bu), true);
check("and carries the configured rate",
  Math.round(bu.rate * 100), Math.round(1.2 * 1.03 * 100));
check("lang is expanded to a locale", bu.lang, "en-US");
bspeaker.stop();
check("stopping a browser speaker cancels the synth",
  window.speechSynthesis.cancelled, 1);

class FakeAudioContext {
  async decodeAudioData(bytes) {
    if (window.__decodeFail) throw new Error("bad audio");
    return { length: bytes.byteLength };
  }
  createBufferSource() {
    const node = { buffer: null, onended: null,
                   connect() {}, start() { node.started = true; },
                   stop() { node.stopped = true; } };
    FakeAudioContext.lastNode = node;
    return node;
  }
  get destination() { return {}; }
}
window.AudioContext = FakeAudioContext;

let lastFetch = null;
window.fetch = async (url, init) => {
  lastFetch = { url, init };
  if (window.__fetchFail) return { ok: false, status: 503 };
  return { ok: true, arrayBuffer: async () => new ArrayBuffer(8) };
};

const pspeaker = createPiperSpeaker({ rate: 1.4 });
const handle = pspeaker.speak("\u0645\u0631\u062d\u0628\u0627", "ar-LB");
let ended = 0;
handle.onend = () => { ended++; };
await new Promise(res => setTimeout(res, 10));

check("piper posts to the speak endpoint",
  [lastFetch.url, JSON.parse(lastFetch.init.body)],
  ["/api/voice/speak", { text: "\u0645\u0631\u062d\u0628\u0627",
                        language: "ar-LB", rate: 1.4 }]);
check("playback is started once audio is decoded",
  FakeAudioContext.lastNode.started, true);

FakeAudioContext.lastNode.onended();
check("ending playback fires onend", ended, 1);

const handle2 = pspeaker.speak("more text", "en");
let ended2 = 0;
handle2.onend = () => { ended2++; };
await new Promise(res => setTimeout(res, 10));
pspeaker.stop();
FakeAudioContext.lastNode.onended();
check("stopping suppresses onend (true barge-in, not a delayed finish)",
  ended2, 0);
check("and actually stops the node", FakeAudioContext.lastNode.stopped, true);

window.__fetchFail = true;
const handle3 = pspeaker.speak("x", "en");
let failed3 = 0;
handle3.onerror = () => { failed3++; };
await new Promise(res => setTimeout(res, 10));
check("a failed request calls onerror rather than hanging", failed3, 1);
window.__fetchFail = false;

window.__decodeFail = true;
const handle4 = pspeaker.speak("x", "en");
let failed4 = 0;
handle4.onerror = () => { failed4++; };
await new Promise(res => setTimeout(res, 10));
check("audio that fails to decode also calls onerror", failed4, 1);
window.__decodeFail = false;

inject("window.__auto1 = livePickSpeaker({ speak_engine: 'auto', speak_available: true }).speak('x', 'en') instanceof window.SpeechSynthesisUtterance");
check("auto prefers piper when the backend says it is installed",
  ev("__auto1"), false);
inject("window.__auto2 = livePickSpeaker({ speak_engine: 'auto', speak_available: false }).speak('x', 'en') instanceof window.SpeechSynthesisUtterance");
check("auto falls back to the browser voice when piper is not installed",
  ev("__auto2"), true);
inject("window.__forced = livePickSpeaker({ speak_engine: 'browser', speak_available: true })");
inject("window.__isBrowserForced = __forced.speak('x').constructor === window.SpeechSynthesisUtterance");
check("an explicit browser setting is never overridden",
  ev("__isBrowserForced"), true);

inject("liveSpeaker = createPiperSpeaker({ rate: 1.0 })");
inject("liveSetRate(1.5)");
check("the slider's rate is clamped to the documented range and saved",
  ev("window.__prefs.speakRate"), 1.5);
inject("const h = liveSpeaker.speak('x', 'en')");
await new Promise(res => setTimeout(res, 10));
check("and is used for the very next utterance",
  JSON.parse(lastFetch.init.body).rate, 1.5);
inject("liveSetRate(9)");
check("an out-of-range rate is clamped rather than sent as-is",
  ev("window.__prefs.speakRate"), 1.6);

console.log("\n=== push-to-talk: browser listener hold session ===");

let heardFinal = null, heardInterim = null;
const ptListener = createBrowserListener({
  lang: "en-US",
  cfg: { capture: "ptt" },
  onText: ({ final, interim }) => { heardFinal = final; heardInterim = interim; },
});
check("start() in ptt mode is just a capability probe, no session yet",
  await ptListener.start(), true);
await ptListener.holdStart();
const prec = FakeRecognition.last;
check("holding opens a continuous, interim-capable recognition session",
  [prec.continuous, prec.interimResults], [true, true]);
prec.feed([r("hello there", true)]);
ptListener.holdEnd();
check("releasing reports the finished phrase",
  heardFinal, "hello there ");
check("and ends the recognition session", prec.started, false);

console.log("\n=== push-to-talk: live.js wiring ===");

inject(`
  window.__fakeListener = {
    holdStart: () => { window.__fakeListener.started = true; },
    holdEnd: () => { window.__fakeListener.ended = true; },
  };
  liveListener = window.__fakeListener;
  liveOn = false;
  livePttOn = true;
  window.__status = null;
`);
inject("liveHoldStart()");
check("holding does nothing while the live session is off",
  [ev("window.__fakeListener.started"), ev("window.__status")], [undefined, null]);

inject(`
  liveOn = true;
  livePttOn = false;
`);
inject("liveHoldStart()");
check("holding does nothing when push-to-talk is turned off",
  [ev("window.__fakeListener.started"), ev("window.__status")], [undefined, null]);

inject("livePttOn = true;");
inject("liveHoldStart()");
check("holding starts the listener and reports a hearing status",
  [ev("window.__fakeListener.started"), ev("window.__status")], [true, "hearing"]);

inject("liveBusy = false;");
inject("liveHoldEnd()");
check("releasing ends the listener and returns to listening",
  [ev("window.__fakeListener.ended"), ev("window.__status")], [true, "listening"]);

inject("liveBusy = true;");
inject("liveHoldStart(); liveHoldEnd();");
check("while the agent is working, releasing reports working instead",
  ev("window.__status"), "working");
inject("liveBusy = false;");

inject("livePttToggle(false)");
check("turning push-to-talk off updates the flag and is saved",
  [ev("livePttOn"), ev("window.__prefs.pushToTalk")], [false, false]);

inject("livePttToggle(true)");
check("turning push-to-talk back on is saved too",
  [ev("livePttOn"), ev("window.__prefs.pushToTalk")], [true, true]);

console.log("\n=== live captions ===");

const capbox = window.document.createElement("div");
capbox.id = "livecaption";
window.document.body.appendChild(capbox);

inject(`
  liveHush = function () {
    liveQueue = [];
    liveSpeaking = false;
    liveSaidEnd = Date.now();
    liveCaption("");
    if (liveSpeaker) { try { liveSpeaker.stop(); } catch (e) { /* already gone */ } }
  };
  liveListener = null;
  liveOn = true;
  liveSpeaker = createBrowserSpeaker({ rate: 1.0 });
  liveLang = "en-US";
`);
inject("liveSpeak('hello world. second part.')");
check("the caption shows the first chunk being spoken",
  ev("$('livecaption').textContent"), "hello world.");
inject(`
  const _spoken = window.speechSynthesis.spoken;
  _spoken[_spoken.length - 1].onend();
`);
check("and updates to the next chunk once the first finishes",
  ev("$('livecaption').textContent"), "second part.");
inject(`
  const _spoken2 = window.speechSynthesis.spoken;
  _spoken2[_spoken2.length - 1].onend();
`);
check("the last spoken line stays visible once the queue is empty",
  ev("$('livecaption').textContent"), "second part.");
inject("liveHush()");
check("interrupting the speech clears the caption",
  ev("$('livecaption').textContent"), "");
inject("liveSpeak('one more line.')");
check("a fresh utterance shows its caption again",
  ev("$('livecaption').textContent"), "one more line.");
inject("liveStop()");
check("stopping the live session clears the caption",
  ev("$('livecaption').textContent"), "");

console.log("\n=== wake word: matcher ===");
check("the phrase is found as a whole word sequence",
  wakeWordHeard("okay hey agent please listen", "hey agent"), true);
check("partial word matches do not count",
  wakeWordHeard("they agently obeyed", "hey agent"), false);
check("case and punctuation do not matter",
  wakeWordHeard("Hey, Agent!!", "hey agent"), true);
check("a different phrase does not match",
  wakeWordHeard("hello there", "hey agent"), false);
check("an empty phrase never matches", wakeWordHeard("hey agent", ""), false);
check("empty heard text never matches", wakeWordHeard("", "hey agent"), false);

console.log("\n=== wake word: standby lifecycle ===");
inject(`
  liveOn = false;
  liveWakeWord = true;
  liveWakePhrase = "hey agent";
  standbyListener = null;
  window.__toggled = 0;
  liveToggle = () => { window.__toggled = (window.__toggled || 0) + 1;
                       return Promise.resolve(); };
  window.__standbyReady = false;
  standbyStart().then(() => { window.__standbyReady = true; });
`);
await new Promise(res => setTimeout(res, 20));
check("enabling wake word starts a standby recognition session",
  FakeRecognition.last.started, true);

FakeRecognition.last.feed([r("hey agent", true)]);
check("hearing the phrase hands off to the normal live-mode toggle",
  ev("window.__toggled"), 1);
check("and the standby listener releases the mic",
  ev("!!standbyListener"), false);

inject(`
  window.__standbyReady2 = false;
  standbyStart().then(() => { window.__standbyReady2 = true; });
`);
await new Promise(res => setTimeout(res, 20));
FakeRecognition.last.feed([r("just some chatter", true)]);
check("ordinary speech does not trigger the toggle",
  ev("window.__toggled"), 1);
check("and standby keeps listening",
  ev("!!standbyListener"), true);

inject("liveWakeWordToggle(false)");
check("turning wake word off stops standby",
  ev("!!standbyListener"), false);
check("and persists the preference",
  ev("window.__prefs.wakeWord"), false);

inject("liveWakeWordToggle(true, 'ok computer')");
await new Promise(res => setTimeout(res, 20));
check("turning it back on can set a custom phrase",
  ev("liveWakePhrase"), "ok computer");
check("and persists it",
  ev("window.__prefs.wakePhrase"), "ok computer");
check("and standby is listening again under the new phrase",
  ev("!!standbyListener"), true);

inject("standbyStop(); liveWakeWord = false;");

console.log("\n=== turn timing marks ===");
{
  const real = window.Date.now;
  let t = 1000;
  window.Date.now = () => t;
  window.console.info = () => {};
  window.voiceTurns.length = 0;
  window.liveMark("audio");
  check("a mark with no turn open is ignored", window.voiceTurns.length, 0);
  window.liveMark("end"); t = 1400;
  window.liveMark("heard"); t = 1900;
  window.liveMark("final"); t = 2100;
  window.liveMark("audio");
  check("a turn records each stage", JSON.parse(JSON.stringify(window.voiceTurns[0])),
        { stt_ms: 400, reply_ms: 500, tts_ms: 200, total_ms: 1100 });
  window.liveMark("audio");
  check("the second sentence does not add a turn", window.voiceTurns.length, 1);
  window.Date.now = real;
}

console.log(`\n${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
