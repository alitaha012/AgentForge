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
                      { url: "http://localhost", runScripts: "outside-only" });
const { window } = dom;


window.$ = (id) => window.document.getElementById(id);

const src = fs.readFileSync(ROOT + "/js/features/live.js", "utf8");
window.eval(src);
const { splitForSpeech, stepTurn, frameLevel, liveNarrate, liveFiles } = window;

const CFG = { speech_ms: 120, silence_ms: 700, min_utterance_ms: 350,
              max_utterance_ms: 30000, barge_ms: 320, noise_floor: 0.014 };


console.log("\n=== splitting a reply for speech ===");

check("a plain sentence is one chunk",
  splitForSpeech("The workbook is ready."), ["The workbook is ready."]);
check("two sentences are two chunks",
  splitForSpeech("It is done. Four claims were honoured."),
  ["It is done.", "Four claims were honoured."]);
check("empty text says nothing", splitForSpeech(""), []);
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

console.log(`\n${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
