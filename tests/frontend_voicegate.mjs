// Owner-only listening: the decision rule, the request flag, and the wiring.
import fs from "node:fs";
import { JSDOM } from "jsdom";
const ROOT = process.argv[2] || "frontend";
let pass = 0, fail = 0;
function check(what, got, want) {
  const ok = JSON.stringify(got) === JSON.stringify(want);
  if (ok) { pass++; console.log(`  [PASS] ${what}`); }
  else { fail++; console.log(`  [FAIL] ${what}\n         want ${JSON.stringify(want)}\n          got ${JSON.stringify(got)}`); }
}
const dom = new JSDOM(`<!doctype html><div id="livebar"><span id="livetext"></span></div>`, { url: "http://localhost", runScripts: "dangerously" });
const { window } = dom;
const inject = (c) => { const s = window.document.createElement("script"); s.textContent = c; window.document.body.appendChild(s); };
const ev = (e) => { inject("window.__v=(" + e + ")"); return window.__v; };
let enrolled = true, sent = [];
window.api = async (path, opt = {}) => {
  if (path === "/api/voice/id") return { json: async () => ({ available: true, enrolled }) };
  if (path === "/api/voice") { sent.push(opt.body); return { json: async () => ({ text: "hi", speaker: { band: "match" } }) }; }
  throw new Error("unexpected " + path);
};
inject(fs.readFileSync(ROOT + "/js/features/voicegate.js", "utf8"));
inject(fs.readFileSync(ROOT + "/js/features/listener.js", "utf8"));

console.log("gate off until a voice is enrolled");
enrolled = false; ev("vgLoad()"); await new Promise(r => setTimeout(r, 10));
check("not enrolled -> off", ev("VG.on"), false);
enrolled = true; ev("vgLoad()"); await new Promise(r => setTimeout(r, 10));
check("enrolled -> on", ev("VG.on"), true);

console.log("decision rule");
check("no verdict reads", ev("vgDecide(null, 1000).accept"), true);
check("band off reads", ev("vgDecide({band:'off'}, 1000).accept"), true);
check("match reads and is the owner", ev("vgDecide({band:'match'}, 1000)"), { accept: true, owner: true, why: "" });
check("other voice ignored", ev("vgDecide({band:'other'}, 1000).accept"), false);
check("uncertain ignored", ev("vgDecide({band:'uncertain'}, 1000).accept"), false);
check("short with no earlier owner turn ignored", ev("vgDecide({band:'short'}, 1000).accept"), false);
ev("vgNote(1000)");
check("short inside the window reads", ev("vgDecide({band:'short'}, 5000).accept"), true);
check("short just after the window ignored", ev("vgDecide({band:'short'}, 9001).accept"), false);
check("short never wakes from standby", ev("vgDecide({band:'short'}, 2000, true).accept"), false);
check("short follow-up does not extend the window", ev("vgDecide({band:'short'}, 5000).owner"), false);
check("standby still needs a match", ev("vgDecide({band:'other'}, 2000, true).accept"), false);

console.log("the request asks for the check only when told to");
const blob = new window.Blob(["x"]);
await ev("listenerTranscribe(new Blob(['x']), 'c.wav', 'en', true)");
await ev("listenerTranscribe(new Blob(['x']), 'c.wav', 'en', false)");
check("verify=1 sent when on", sent[0].get("verify"), "1");
check("no verify field when off", sent[1].get("verify"), null);

console.log("an ignored voice never becomes text");
inject(`window.__got = []; window.__skip = [];
  const h = { cfg: {}, verify: () => true, onSpeaker: (sp) => sp.band === "match", onFinal: (t) => __got.push(t), onEmpty: () => __skip.push("empty") };
  window.__deliver = createWhisperListener(h)._deliver;`);
check("listener exposes its delivery step", ev("typeof __deliver"), "function");
window.api = async () => ({ json: async () => ({ text: "secret words", speaker: { band: "other" } }) });
await ev("__deliver(new Blob(['x']), 'c.wav')");
check("other voice: nothing delivered", ev("__got.length + __skip.length"), 0);
window.api = async () => ({ json: async () => ({ text: "hello", speaker: { band: "match" } }) });
await ev("__deliver(new Blob(['x']), 'c.wav')");
check("owner: text delivered", ev("__got"), ["hello"]);
window.api = async () => ({ json: async () => ({ text: "", speaker: { band: "match" } }) });
await ev("__deliver(new Blob(['x']), 'c.wav')");
check("owner with no words: still counts as empty", ev("__skip"), ["empty"]);

console.log(`\n${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
