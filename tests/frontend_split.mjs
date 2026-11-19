/* Resizable panes.
 *
 * The two columns already had a draggable divider. The panes stacked inside
 * the right column did not: a run with seven agents fills the crew strip, a
 * long trace fills the middle, and a workspace with a dozen files needs more
 * room than one with two -- all competing for one column on a ratio chosen
 * once in a stylesheet.
 *
 * Usage: node tests/frontend_split.mjs [frontend-dir]
 */
import { JSDOM } from "jsdom";
import { readFileSync } from "fs";
import { join } from "path";

const ROOT = process.argv[2] || "frontend";
const dom = new JSDOM(`<!doctype html><body><main>
  <div class="crew" id="crew"></div>
  <div class="vgrip" id="crew-grip"></div>
  <div class="vgrip" id="files-grip"></div>
  <div class="files" id="files"><div class="files-head" id="files-head">
    <span>Workspace</span><button id="btn-x">x</button></div></div>
</main></body>`, { runScripts: "outside-only" });
const w = dom.window;

let saved = {};
const src = readFileSync(join(ROOT, "js/core/split.js"), "utf8");
w.eval(`
  const $ = id => document.getElementById(id);
  let _p = {};
  const prefs = () => _p;
  const savePref = (k, v) => { _p[k] = v; window.__saved = _p; };
` + src.slice(src.indexOf("function wireVSplit")));

// jsdom reports 0 height for everything, so stand in for layout
const H = {};
for (const id of ["crew", "files"]) {
  const el = w.document.getElementById(id);
  el.getBoundingClientRect = () => ({ height: H[id] ?? 100 });
}
w.eval("wireVSplits();");

let bad = 0;
const chk = (n, got, want) => {
  const ok = got === want; bad += ok ? 0 : 1;
  console.log(`  ${ok ? "ok  " : "FAIL"} ${n}${ok ? "" : ` (got ${got})`}`);
};
const drag = (grip, fromY, toY) => {
  const g = w.document.getElementById(grip);
  g.setPointerCapture = () => {};
  g.dispatchEvent(new w.MouseEvent("pointerdown", { clientY: fromY, bubbles: true }));
  g.dispatchEvent(new w.MouseEvent("pointermove", { clientY: toY, bubbles: true }));
  g.dispatchEvent(new w.MouseEvent("pointerup", { clientY: toY, bubbles: true }));
};

console.log("Resizable panes");
H.crew = 100;
drag("crew-grip", 200, 260);          // handle below its pane: down = taller
chk("dragging the crew grip down makes it taller",
    w.document.getElementById("crew").style.height, "160px");

H.files = 100;
drag("files-grip", 400, 340);         // handle above its pane: up = taller
chk("dragging the files grip up makes it taller",
    w.document.getElementById("files").style.height, "160px");

H.crew = 100;
drag("crew-grip", 200, 10);           // far past the floor
chk("a pane cannot be dragged away entirely",
    w.document.getElementById("crew").style.height, "56px");
H.crew = 100;
drag("crew-grip", 200, 5000);         // far past the ceiling
chk("nor can it swallow the column",
    w.document.getElementById("crew").style.height, "420px");

chk("the size is remembered", typeof w.__saved.crewH, "number");
chk("the cursor class is cleaned up",
    w.document.querySelector("main").classList.contains("vdragging"), false);

w.document.getElementById("crew-grip")
 .dispatchEvent(new w.MouseEvent("dblclick", { bubbles: true }));
chk("double-click returns it to the stylesheet's height",
    w.document.getElementById("crew").style.height, "");

const g = w.document.getElementById("crew-grip");
H.crew = 100;
g.dispatchEvent(new w.KeyboardEvent("keydown", { key: "ArrowDown", bubbles: true }));
chk("arrow keys resize it too",
    w.document.getElementById("crew").style.height, "116px");

// the pane's header is a handle too: a 1px line is honest and unhittable
H.files = 100;
const head = w.document.getElementById("files-head");
head.setPointerCapture = () => {};
head.dispatchEvent(new w.MouseEvent("pointerdown", { clientY: 400, bubbles: true }));
head.dispatchEvent(new w.MouseEvent("pointermove", { clientY: 340, bubbles: true }));
head.dispatchEvent(new w.MouseEvent("pointerup", { clientY: 340, bubbles: true }));
chk("the workspace header drags the pane too",
    w.document.getElementById("files").style.height, "160px");

// but a control inside that header is still a control
H.files = 100;
w.document.getElementById("files").style.height = "";
const btn = w.document.getElementById("btn-x");
btn.dispatchEvent(new w.MouseEvent("pointerdown", { clientY: 400, bubbles: true }));
btn.dispatchEvent(new w.MouseEvent("pointermove", { clientY: 340, bubbles: true }));
btn.dispatchEvent(new w.MouseEvent("pointerup", { clientY: 340, bubbles: true }));
chk("a button in the header does not start a drag",
    w.document.getElementById("files").style.height, "");

console.log(bad ? `\n${bad} failed` : "\n10 passed, 0 failed");
process.exit(bad ? 1 : 0);
