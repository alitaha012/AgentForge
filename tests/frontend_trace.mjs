/* The trace expander.
 *
 * "show all" was dead during a live run. The click handlers were attached
 * by wireTraceRows(), which runs only in the full re-render, while
 * addEvent() appends each streamed row with insertAdjacentHTML. So every
 * row that arrived while the run was happening had a button with nothing
 * behind it -- and the long results, the ones worth opening, were exactly
 * those. Toggling a filter forced a re-render and it started working, which
 * is why it looked intermittent rather than broken.
 *
 * Usage: node tests/frontend_trace.mjs [frontend-dir]
 */
import { JSDOM } from "jsdom";
import { readFileSync } from "fs";
import { join } from "path";

const ROOT = process.argv[2] || "frontend";
const dom = new JSDOM(`<!doctype html><body><div id="right"></div></body>`,
                      { runScripts: "outside-only" });
const w = dom.window;
w.navigator.clipboard = { writeText: async () => {} };

const src = readFileSync(join(ROOT, "js/features/trace.js"), "utf8");
const shims = `
  const $ = id => document.getElementById(id);
  const KIND_WORD = {};
  const esc = s => String(s).replace(/[&<>"]/g, c =>
    ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
`;
const from = src.indexOf("const CLIP");
const to = src.indexOf("\nfunction wireBrief");
w.eval(shims + src.slice(from, to > -1 ? to : src.length));

let bad = 0;
const chk = (name, got, want) => {
  const ok = got === want;
  bad += ok ? 0 : 1;
  console.log(`  ${ok ? "ok  " : "FAIL"} ${name}${ok ? "" : ` (got ${got})`}`);
};
const LONG = JSON.stringify("x".repeat(400));
const add = (who) => w.eval(
  `document.getElementById("right").insertAdjacentHTML("beforeend",
     evHtml({kind:"answered", agent:${JSON.stringify(who)}, text:${LONG}}));`);
const click = (el) =>
  el.dispatchEvent(new w.MouseEvent("click", { bubbles: true }));

console.log("Trace expander");
add("a");
w.eval("wireTraceRows();");
let rows = w.document.querySelectorAll(".ev");
chk("a long result gets a show-all button",
    !!rows[0].querySelector(".more"), true);
chk("it starts closed", rows[0].classList.contains("open"), false);
click(rows[0].querySelector(".more"));
chk("clicking it opens the row", rows[0].classList.contains("open"), true);

add("b");                                   // streamed in after wiring
rows = w.document.querySelectorAll(".ev");
click(rows[1].querySelector(".more"));
chk("a row streamed in later also opens",
    rows[1].classList.contains("open"), true);

w.eval(`document.getElementById("right").innerHTML =
          evHtml({kind:"answered", agent:"c", text:${LONG}});`);
const after = w.document.querySelector(".ev");
click(after.querySelector(".more"));
chk("a row after a full re-render opens", after.classList.contains("open"), true);

const copy = after.querySelector(".copy");
chk("every row carries a copy button", !!copy, true);
click(copy);

console.log(bad ? `\n${bad} failed` : "\n6 passed, 0 failed");
process.exit(bad ? 1 : 0);
