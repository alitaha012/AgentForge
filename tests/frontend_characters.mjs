// The 2D robot: same look rules as the 3D one (DESIGN.md section 8), gesture hooks, and its own CSS rules.
import fs from "node:fs";
import { JSDOM } from "jsdom";
const ROOT = process.argv[2] || "frontend";
let pass = 0, fail = 0;
function check(what, got, want) {
  const ok = JSON.stringify(got) === JSON.stringify(want);
  if (ok) { pass++; console.log(`  [PASS] ${what}`); }
  else { fail++; console.log(`  [FAIL] ${what}\n         want ${JSON.stringify(want)}\n          got ${JSON.stringify(got)}`); }
}
const dom = new JSDOM(`<!doctype html><body></body>`, { url: "http://localhost", runScripts: "dangerously" });
const { window } = dom;
const inject = (c) => { const s = window.document.createElement("script"); s.textContent = c; window.document.body.appendChild(s); };
const ev = (e) => { inject("window.__v=(" + e + ")"); return window.__v; };
inject(`function esc(s){return String(s).replace(/[&<>"]/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]))}`);
inject(fs.readFileSync(ROOT + "/js/features/figures.js", "utf8"));

const a = ev(`figure("Barista")`), b = ev(`figure("Barista")`), lead = ev(`figure("Maya",{lead:true})`);
check("the same name always draws the same robot", a, b);
check("head, arms and hop group are there", ["f-all", "f-head", "f-arm l", "f-arm r", "visor"].every(c => a.includes(c)), true);
check("the lead is the square-headed one", [lead.includes('rx="3"'), a.includes('rx="6"')], [true, true]);
const hueOf = (s) => +/hsl\((\d+) /.exec(s)[1];
check("hue matches the 3D office's hue", hueOf(a), ev(`FIG_HUES[hash32("Barista") % FIG_HUES.length]`));
check("a name with markup is escaped", ev(`figure("<b>x</b>")`).includes("<b>x"), false);

const css = fs.readFileSync(ROOT + "/styles/characters.css", "utf8");
check("gestures are inside no-preference", /prefers-reduced-motion: no-preference\)[\s\S]*fig-wave[\s\S]*fig-hop/.test(css), true);
check("reduced motion switches the figures off", /prefers-reduced-motion: reduce\)[\s\S]*\.figure \*/.test(css), true);
const tokens = fs.readFileSync(ROOT + "/styles/tokens.css", "utf8");
check("control border and character motion tokens exist", ["--edge:", "--d-char:", "--ease-spring:"].every(t => tokens.includes(t)), true);
check("the stylesheet is linked", fs.readFileSync(ROOT + "/index.html", "utf8").includes("/static/styles/characters.css"), true);
console.log(`\n${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
