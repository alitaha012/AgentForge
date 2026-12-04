// Speculative end of turn: whisper starts after the early silence, the turn is
// confirmed later, and a pause inside a sentence must not cut it in two.
import fs from "node:fs";
import { JSDOM } from "jsdom";

const ROOT = process.argv[2] || "frontend";
let pass = 0, fail = 0;
function check(what, ok, note = "") {
  if (ok) { pass++; console.log(`  [PASS] ${what}`); }
  else { fail++; console.log(`  [FAIL] ${what} ${note}`); }
}

const dom = new JSDOM("<!doctype html>", { url: "http://localhost", runScripts: "outside-only" });
const w = dom.window;
w.eval(fs.readFileSync(ROOT + "/js/features/listener.js", "utf8")
       + "\nwindow.createEndpointHold = createEndpointHold;");

// fake clock: timers fire when we advance time
let now = 0, timers = [];
const setTimer = (fn, ms) => { const t = { fn, at: now + ms, on: true }; timers.push(t); return t; };
const clearTimer = (t) => { if (t) t.on = false; };
const advance = (ms) => {
  const end = now + ms;
  for (;;) {
    const next = timers.filter(t => t.on && t.at <= end).sort((a, b) => a.at - b.at)[0];
    if (!next) break;
    now = next.at; next.on = false; next.fn();
  }
  now = end;
};
const tick = () => new Promise(r => setImmediate(r));

function make() {
  timers = []; now = 0;
  const log = { sent: [], confirmed: [] };
  const hold = w.createEndpointHold({
    early_ms: 300, confirm_ms: 700, setTimer, clearTimer,
    transcribe: async (audio) => { log.sent.push(audio.length); return { text: "len " + audio.length }; },
    confirm: async (result) => { log.confirmed.push((await result).text); },
  });
  return { hold, log };
}

{
  const { hold, log } = make();
  hold.ended(new w.Float32Array(1000));
  check("whisper starts at once, before the turn is confirmed", log.sent.length === 1 && log.confirmed.length === 0);
  advance(399);
  check("not confirmed before the full silence", log.confirmed.length === 0);
  advance(1); await tick();
  check("confirmed after the full silence with the early result", log.confirmed.length === 1 && log.confirmed[0] === "len 1000");
}
{
  const { hold, log } = make();
  hold.ended(new w.Float32Array(1000));
  advance(200);
  check("resuming speech cancels the early guess", hold.resumed() === true);
  advance(1000); await tick();
  check("nothing is delivered for the cancelled guess", log.confirmed.length === 0);
  hold.ended(new w.Float32Array(500));
  check("the two pieces of speech are sent as one clip", log.sent[1] === 1500, JSON.stringify(log.sent));
  advance(400); await tick();
  check("the joined clip is delivered once", log.confirmed.length === 1 && log.confirmed[0] === "len 1500");
}
{
  const { hold } = make();
  check("resumed with nothing pending does nothing", hold.resumed() === false);
}
console.log(`${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
