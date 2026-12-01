// The Piper speaker should synthesise the next sentence while the current
// one plays, so the gap between sentences is not the server's synth time.
import fs from "node:fs";
import { JSDOM } from "jsdom";

const ROOT = process.argv[2] || "frontend";
let pass = 0, fail = 0;
function check(what, ok, note = "") {
  if (ok) { pass++; console.log(`  [PASS] ${what}`); }
  else { fail++; console.log(`  [FAIL] ${what} ${note}`); }
}

const SYNTH_MS = 150, PLAY_MS = 200;

async function run(usePrefetch) {
  const dom = new JSDOM("<!doctype html>", { url: "http://localhost", runScripts: "outside-only" });
  const w = dom.window;
  let fetches = [];
  w.fetch = async (url, opts) => {
    const text = JSON.parse(opts.body).text;
    fetches.push({ text, at: Date.now() });
    await new Promise(r => setTimeout(r, SYNTH_MS));
    return { ok: true, arrayBuffer: async () => new ArrayBuffer(8) };
  };
  w.AudioContext = function () {
    this.destination = {};
    this.decodeAudioData = async () => ({});
    this.createBufferSource = () => {
      const n = { connect() {}, stop() { clearTimeout(n.t); },
        start() { n.t = setTimeout(() => n.onended && n.onended(), PLAY_MS); } };
      return n;
    };
  };
  w.eval(fs.readFileSync(ROOT + "/js/features/listener.js", "utf8")
         + "\nwindow.createPiperSpeaker = createPiperSpeaker;");
  const sp = w.createPiperSpeaker({ rate: 1 });
  const lines = ["one", "two", "three"];
  const starts = [], ends = [];
  const t0 = Date.now();
  for (let i = 0; i < lines.length; i++) {
    await new Promise((resolve) => {
      if (usePrefetch && lines[i + 1]) sp.prefetch(lines[i + 1], "en");
      const h = sp.speak(lines[i], "en");
      starts.push(Date.now() - t0);
      h.onend = () => { ends.push(Date.now() - t0); resolve(); };
    });
  }
  return { total: Date.now() - t0, fetches: fetches.length };
}

const plain = await run(false);
const pre = await run(true);
console.log(`  without prefetch ${plain.total} ms, with prefetch ${pre.total} ms`);
check("prefetch removes most of the gaps", pre.total < plain.total - SYNTH_MS);
check("each sentence is fetched once", pre.fetches === 3, `got ${pre.fetches}`);
console.log(`${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
