import fs from "node:fs";
import { JSDOM } from "jsdom";
const ROOT = process.argv[2] || "frontend";
let pass = 0, fail = 0;
function check(what, got, want) {
  const ok = JSON.stringify(got) === JSON.stringify(want);
  if (ok) { pass++; console.log(`  [PASS] ${what}`); }
  else { fail++; console.log(`  [FAIL] ${what}\n         want ${JSON.stringify(want)}\n          got ${JSON.stringify(got)}`); }
}
const dom = new JSDOM(`<!doctype html><div class="office" id="office3d" hidden></div>`, { url: "http://localhost", runScripts: "dangerously" });
const { window } = dom;
const inject = (c) => { const s = window.document.createElement("script"); s.textContent = c; window.document.body.appendChild(s); };
const ev = (e) => { inject("window.__v=(" + e + ")"); return window.__v; };
inject(`var MAP={state:{},spec:null,model:null}; function setMapView(){}; `);
inject(fs.readFileSync(ROOT + "/js/features/office3d.js", "utf8"));
const model = { nodes: [
  { name: "Maya", level: 0, parent: null, dept: "" },
  { name: "A", level: 1, parent: "Maya", dept: "Kitchen" },
  { name: "B", level: 1, parent: "Maya", dept: "Kitchen" },
  { name: "C", level: 1, parent: "Maya", dept: "Front" },
  { name: "D", level: 1, parent: "Maya", dept: "Front" },
] };
window.__m = model;
const L = ev("officeLayout(window.__m)");
check("one desk per agent", L.desks.length, 5);
check("root first at z=0", [L.desks[0].name, L.desks[0].z], ["Maya", 0]);
check("unique positions", new Set(L.desks.map(d => d.x + "," + d.z)).size, 5);
check("others sit in front of root", L.desks.slice(1).every(d => d.z > 0), true);
check("same department adjacent", L.desks.slice(1).map(d => d.name).join(""), "ABCD");
const one = ev("officeLayout({nodes:[{name:'Solo',level:0,parent:null}]})");
check("single agent layout", one.desks.length, 1);
console.log(`\n${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
