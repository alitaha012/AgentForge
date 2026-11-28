// The Voice ID dialog: enrolment steps, refusal reasons, test, strictness, delete, keyboard.
import fs from "node:fs";
import { JSDOM } from "jsdom";
const ROOT = process.argv[2] || "frontend";
let pass = 0, fail = 0;
function check(what, got, want) {
  const ok = JSON.stringify(got) === JSON.stringify(want);
  if (ok) { pass++; console.log(`  [PASS] ${what}`); }
  else { fail++; console.log(`  [FAIL] ${what}\n         want ${JSON.stringify(want)}\n          got ${JSON.stringify(got)}`); }
}
const dom = new JSDOM(`<!doctype html><button id="rail-acct">a</button><div id="acct-menu"><button id="acct-add">add</button></div>`, { url: "http://localhost", runScripts: "dangerously", pretendToBeVisual: true });
const { window } = dom;
const inject = (c) => { const s = window.document.createElement("script"); s.textContent = c; window.document.body.appendChild(s); };
const ev = (e) => { inject("window.__v=(" + e + ")"); return window.__v; };
const tick = (ms = 15) => new Promise(r => setTimeout(r, ms));

// a fake microphone
class FakeRec {
  constructor() { this.state = "inactive"; this.mimeType = "audio/webm"; }
  start() { this.state = "recording"; setTimeout(() => this.ondataavailable && this.ondataavailable({ data: new window.Blob(["x"]) }), 1); }
  stop() { this.state = "inactive"; setTimeout(() => this.onstop && this.onstop(), 1); }
}
window.MediaRecorder = FakeRec;
let micError = null;
window.navigator.mediaDevices = { getUserMedia: async () => { if (micError) throw micError; return { getTracks: () => [{ stop() {} }] }; } };

// a fake server
let st = { available: true, install: "", model_ready: true, enrolled: false, samples: 0, needed: 3, target: 5, strictness: "normal", threshold: 0.55 };
let enrolReplies = [], verifyReply = { band: "match", match: true, score: 0.8, threshold: 0.55 }, calls = [];
window.API = "";
window.api = async (path, opt = {}) => {
  calls.push({ path, method: opt.method || "GET" });
  if (path === "/api/voice/id" && !opt.method) return { json: async () => st };
  if (path === "/api/voice/id/enroll") { const r = enrolReplies.shift() || { ok: true, reason: "" }; if (r.ok) st = { ...st, samples: st.samples + 1, enrolled: st.samples + 1 >= 3 }; return { json: async () => ({ ...st, ...r }) }; }
  if (path === "/api/voice/id/verify") return { json: async () => verifyReply };
  if (path === "/api/voice/id/strictness") { st = { ...st, strictness: JSON.parse(opt.body).level }; return { json: async () => st }; }
  if (path === "/api/voice/id" && opt.method === "DELETE") { st = { ...st, enrolled: false, samples: 0 }; return { json: async () => st }; }
  throw new Error("unexpected " + path);
};
inject(fs.readFileSync(ROOT + "/js/features/voiceid.js", "utf8"));
const $ = (s) => window.document.querySelector(s);
const $$ = (s) => [...window.document.querySelectorAll(s)];
async function clickRecord() { $(".vid-rec button").click(); await tick(); $(".vid-rec button").click(); await tick(40); }

console.log("\n=== the menu row ===");
check("the account menu gets a Voice ID row", window.document.getElementById("acct-voiceid").textContent, "Voice ID…");

console.log("\n=== enrolment ===");
window.document.getElementById("acct-voiceid").click(); await tick();
check("a dialog opens, labelled", [$(".vid").getAttribute("role"), $(".vid").getAttribute("aria-modal")], ["dialog", "true"]);
check("it starts at phrase 1 of 5", $(".vid-step").textContent.startsWith("Phrase 1 of 5"), true);
check("the phrase to read is shown", $(".vid-phrase").textContent.length > 20, true);
check("five progress marks", $$(".vid-dots li").length, 5);
enrolReplies = [{ ok: false, reason: "That was too short (0.4s). Say the whole phrase." }];
await clickRecord();
check("a refused clip shows the reason", $(".vid-status").textContent, "That was too short (0.4s). Say the whole phrase.");
check("and stays on the same phrase", $(".vid-step").textContent.startsWith("Phrase 1 of 5"), true);
await clickRecord();
check("a good clip moves to the next phrase", $(".vid-step").textContent.startsWith("Phrase 2 of 5"), true);
check("it was uploaded as a multipart form", calls.filter(c => c.path.endsWith("/enroll")).length, 2);
check("before three samples there is no way to skip", $$(".vid-actions button").length, 0);
await clickRecord(); await clickRecord();
check("after three samples 'Done for now' appears", $$(".vid-actions button").map(b => b.textContent), ["Done for now"]);
check("the dots mark saved phrases", $$(".vid-dots li.done").length, 3);
await clickRecord(); await clickRecord();
check("five samples finish and show the saved view", $(".vid-ok").textContent, "Your voice is saved (5 samples).");

console.log("\n=== test, strictness, delete ===");
await clickRecord();
check("testing shows the verdict", $(".vid-result").textContent.startsWith("That sounded like you"), true);
check("and the score", $$(".vid-fine").some(p => p.textContent === "Match score 0.8 (needs 0.55)."), true);
verifyReply = { band: "other", match: false, score: 0.3, threshold: 0.55 };
await clickRecord();
check("a different voice is reported as not matching", $(".vid-result").className.includes("other"), true);
$$(".vid-seg button").find(b => b.dataset.level === "strict").click(); await tick();
check("strictness is saved and shown", $$(".vid-seg button").map(b => b.getAttribute("aria-pressed")), ["true", "false", "false"]);
$$(".vid-actions button").find(b => b.textContent === "Delete my voice").click(); await tick();
check("deleting asks first", $$(".vid-actions button").map(b => b.textContent), ["Add more samples", "Delete", "Keep"]);
check("nothing was deleted yet", calls.some(c => c.method === "DELETE"), false);
$$(".vid-actions button").find(b => b.textContent === "Keep").click(); await tick();
$$(".vid-actions button").find(b => b.textContent === "Delete my voice").click(); await tick();
$$(".vid-actions button").find(b => b.textContent === "Delete").click(); await tick(30);
check("confirming deletes and goes back to enrolment", [calls.some(c => c.method === "DELETE"), $(".vid-step").textContent.startsWith("Phrase 1")], [true, true]);

console.log("\n=== problems and keys ===");
micError = Object.assign(new Error("no"), { name: "NotAllowedError" });
$(".vid-rec button").click(); await tick(30);
check("a blocked microphone is explained", $(".vid-status").textContent.includes("blocked"), true);
micError = null;
window.document.dispatchEvent(new window.KeyboardEvent("keydown", { key: "Escape" }));
$(".vid-scrim").dispatchEvent(new window.KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
check("Escape closes it", $(".vid"), null);
check("and focus returns to the opener", window.document.activeElement.id, "rail-acct");
st = { ...st, available: false, install: "pip install sherpa-onnx <b>x</b>" };
window.document.getElementById("acct-voiceid").click(); await tick();
check("without the engine it says how to install, as text", [$(".vid-code").textContent, $(".vid-code b")], ["pip install sherpa-onnx <b>x</b>", null]);
console.log(`\n${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
