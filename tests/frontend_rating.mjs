import fs from "node:fs";
import { JSDOM } from "jsdom";

const ROOT = process.argv[2] || "frontend";
let pass = 0, fail = 0;
function check(what, got, want) {
  const ok = JSON.stringify(got) === JSON.stringify(want);
  if (ok) { pass++; console.log(`  [PASS] ${what}`); }
  else { fail++; console.log(`  [FAIL] ${what}\n         want ${JSON.stringify(want)}\n          got ${JSON.stringify(got)}`); }
}

const html = `<!doctype html><span id="rating" hidden>
  <button id="rate-good" class="rate-btn"></button><button id="rate-bad" class="rate-btn"></button>
  <span id="rate-form" hidden><input id="rate-text"><button id="rate-send"></button></span>
  <span id="rate-note"></span></span>`;
const dom = new JSDOM(html, { url: "http://localhost", runScripts: "dangerously" });
const { window } = dom;
const calls = [];
window.api = async (path, opts) => { calls.push({ path, body: JSON.parse(opts.body) }); return {}; };
const el = window.document.createElement("script");
el.textContent = fs.readFileSync(`${ROOT}/js/features/rating.js`, "utf8");
window.document.body.appendChild(el);
const $ = (id) => window.document.getElementById(id);

console.log("\n=== rating ===");
check("hidden before a run finishes", $("rating").hidden, true);
window.showRating("run-1");
check("shown when a run ends", $("rating").hidden, false);
check("no comment box yet", $("rate-form").hidden, true);
$("rate-good").click();
await new Promise(r => setTimeout(r, 0));
check("good sends +1 for that run", calls[0], { path: "/api/runs/run-1/feedback", body: { rating: 1, comment: "" } });
check("it thanks the person", $("rate-note").textContent, "Thanks. Noted.");
window.showRating("run-2");
check("a new run clears the thanks", $("rate-note").textContent, "");
$("rate-bad").click();
check("not good asks what to change", $("rate-form").hidden, false);
$("rate-text").value = "  too long ";
$("rate-send").click();
await new Promise(r => setTimeout(r, 0));
check("it sends -1 with the trimmed comment", calls[1], { path: "/api/runs/run-2/feedback", body: { rating: -1, comment: "too long" } });
check("the comment box closes after sending", $("rate-form").hidden, true);
window.hideRating();
check("starting a new run hides it again", $("rating").hidden, true);
window.showRating("");
check("nothing to rate, nothing shown", $("rating").hidden, true);

console.log(`\n${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
