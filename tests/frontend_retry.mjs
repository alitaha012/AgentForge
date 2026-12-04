// A slow or failed whisper request is retried; a refusal is not; speech is not dropped on one hiccup.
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
       + "\nwindow.listenerTranscribe = listenerTranscribe; window.__setApi = (f) => { api = f; };");
w.eval("var api;");
const blob = new w.Blob(["x"]);
const fastOpts = (extra = {}) => ({ wait_ms: 1, ...extra });

async function run(script, o) {
  let calls = 0;
  w.eval("var api;");
  w.__setApi(async () => {
    const step = script[Math.min(calls++, script.length - 1)];
    if (step === "ok") return { json: async () => ({ text: "hi" }) };
    if (step === "hang") return await new Promise((_, rej) => {});
    const e = step === "network" ? new Error("down") : Object.assign(new Error("x"), { status: step });
    throw e;
  });
  const retries = [];
  let out, err;
  try { out = await w.listenerTranscribe(blob, "c.wav", "", false, fastOpts({ onRetry: (n, why) => retries.push(why), ...o })); }
  catch (e) { err = e; }
  return { out, err, calls, retries };
}

let r = await run(["ok"]);
check("a good request is sent once", r.calls === 1 && r.out.text === "hi" && r.retries.length === 0);
r = await run(["network", "ok"]);
check("one network failure is retried and succeeds", r.calls === 2 && r.out.text === "hi" && r.retries[0] === "network");
r = await run([503, 503, "ok"]);
check("two server errors are retried", r.calls === 3 && r.out && r.retries.length === 2);
r = await run([503, 503, 503]);
check("after the last try the error says why", r.calls === 3 && r.err && r.err.reason === "server");
r = await run([400, "ok"]);
check("a refusal (400) is not retried", r.calls === 1 && r.err && r.err.reason === "refused");
r = await run(["network", "network", "network"], { retries: 0 });
check("retries can be switched off", r.calls === 1 && r.err.reason === "network");
console.log(`${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
