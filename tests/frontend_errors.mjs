/* Frontend error rendering, checked against the exact payloads the server
   returns.

   A FastAPI validation error puts a LIST of objects in `detail`. Passing
   that to `new Error()` produced "[object Object]" — the worst possible
   failure for a message whose only job is to explain a failure. Section 22
   of full_test.py pins the server side of this contract; this file checks
   that the page reads it.

   Needs node and jsdom, which the Python suite does not:

       npm install jsdom
       node tests/frontend_errors.mjs .

   The argument is the project root. */
import pkg from "jsdom";
import fs from "node:fs";
const { JSDOM, VirtualConsole } = pkg;
const ROOT = process.argv[2];
const vc = new VirtualConsole(); vc.on("jsdomError", ()=>{}); vc.on("error", ()=>{});
const dom = new JSDOM("<!doctype html><html><body></body></html>",
  { runScripts: "dangerously", virtualConsole: vc, url: "http://localhost:8000/" });
const { window } = dom;
window.eval(`var API = location.origin; function showGate(){}`);
window.eval(fs.readFileSync(ROOT + "/js/core/api.js", "utf8"));

let ok = 0, fail = 0;
const chk = (n, got, want) => {
  if (got === want) { ok++; console.log("  ok  ", n); }
  else { fail++; console.log("  FAIL", n, `\n        got  ${JSON.stringify(got)}\n        want ${JSON.stringify(want)}`); }
};

function withResponse(status, body) {
  window.fetch = async () => ({
    ok: status < 400, status, statusText: "Unprocessable Entity",
    json: async () => body,
  });
}
async function msgFor(status, body) {
  withResponse(status, body);
  try { await window.api("/api/chat"); return "no error thrown"; }
  catch (e) { return e.message; }
}

// The exact payload FastAPI returns when session_id is null — this is what
// rendered as "[object Object]".
chk("a FastAPI validation list is readable",
  await msgFor(422, {detail: [
    {type:"string_type", loc:["body","session_id"], msg:"Input should be a valid string"}]}),
  "session_id: Input should be a valid string (422)");

chk("two problems are both named",
  await msgFor(422, {detail: [
    {type:"missing", loc:["body","session_id"], msg:"Field required"},
    {type:"missing", loc:["body","message"], msg:"Field required"}]}),
  "session_id: Field required; message: Field required (422)");

chk("an ordinary string detail is untouched",
  await msgFor(404, {detail: "No such session."}),
  "No such session. (404)");

chk("a bare object detail still says something",
  await msgFor(500, {detail: {msg: "something broke"}}),
  "something broke (500)");

chk("no detail falls back to the status",
  await msgFor(503, {}),
  "Unprocessable Entity (503)");

chk("the message never contains [object Object]",
  (await msgFor(422, {detail: [{loc:["body","x"], msg:"bad"}]})).includes("[object Object]"),
  false);

// the status rides along for the retry logic
withResponse(404, {detail: "No such session."});
try { await window.api("/api/chat"); } catch (e) {
  chk("status is on the error", e.status, 404);
  chk("path is on the error", e.path, "/api/chat");
}

console.log(`\n${ok} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
