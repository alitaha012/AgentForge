/* The delivered-files panel.
 *
 * A run's output used to be a comma list in a system line: no sense of who
 * produced what, no size, no file type. The orchestrator now attributes each
 * file to the agent whose turn created it, and this renders that grouping.
 *
 * Usage: node tests/frontend_delivery.mjs [frontend-dir]
 */
import { JSDOM } from "jsdom";
import { readFileSync } from "fs";
import { join } from "path";

const ROOT = process.argv[2] || "frontend";
const dom = new JSDOM(`<!doctype html><body><div id="chat"></div></body>`,
                      { runScripts: "outside-only" });
const w = dom.window;

const runs = readFileSync(join(ROOT, "js/features/runs.js"), "utf8");
const figs = readFileSync(join(ROOT, "js/features/figures.js"), "utf8");
const shims = `
  const $ = id => document.getElementById(id);
  const esc = s => String(s).replace(/[&<>"]/g, c =>
    ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
  const fmtBytes = n => n < 1024 ? n + " B"
    : n < 1048576 ? (n/1024).toFixed(0) + " KB" : (n/1048576).toFixed(1) + " MB";
  let activeTeam = "team-1";
`;
const slice = (src, from, to) => {
  const a = src.indexOf(from);
  const b = to ? src.indexOf(to) : -1;
  return src.slice(a, b > -1 ? b : src.length);
};
w.eval(shims
  + slice(figs, "function hash32", "function figureCard")
  + slice(runs, "const producedBy", "\nfunction addEvent"));

let bad = 0;
const chk = (n, got, want) => {
  const ok = got === want; bad += ok ? 0 : 1;
  console.log(`  ${ok ? "ok  " : "FAIL"} ${n}${ok ? "" : ` (got ${got})`}`);
};

console.log("Delivered-files panel");
w.eval(`
  noteProduced("vat_line_checker", [{name:"vat_line_errors.csv", bytes:520}]);
  noteProduced("workbook_builder", [{name:"vat_review_workbook.xlsx", bytes:7779}]);
  showProduced(["vat_line_errors.csv","vat_review_workbook.xlsx","memory.md"]);
`);
const d = w.document;
chk("a delivery panel is rendered", !!d.querySelector(".delivery"), true);
chk("one group per producing agent, plus the unattributed",
    d.querySelectorAll(".deliv-group").length, 3);
chk("the producing agent is named",
    [...d.querySelectorAll(".deliv-name")].map(e => e.textContent).join("|"),
    "vat_line_checker|workbook_builder|the team");
chk("each agent gets its own figure",
    d.querySelectorAll(".deliv-group .figure").length, 2);
chk("an unattributed file falls back to the team",
    !!d.querySelector(".deliv-anon"), true);
chk("every file is a download link",
    d.querySelectorAll("a.deliv-file[download]").length, 3);
const xlsx = [...d.querySelectorAll(".deliv-file")]
  .find(a => a.textContent.includes("vat_review_workbook.xlsx"));
chk("the link points at the workspace route",
    xlsx.getAttribute("href").includes("/workspace/file/"), true);
chk("the file type is marked",
    xlsx.querySelector(".mark").textContent.trim(), "XLS".toLowerCase());
chk("the size is shown", xlsx.querySelector(".sz").textContent.trim(), "8 KB");

// a file claimed by an agent but absent from the end-of-run diff is not
// shown. `const producedBy` is scoped to its eval, so a fresh evaluation is
// how this harness gets a clean map rather than reaching into it.
d.getElementById("chat").innerHTML = "";
w.eval(shims + slice(runs, "const producedBy", "\nfunction addEvent"));
w.eval(`
  noteProduced("ghost", [{name:"never_written.docx", bytes:10}]);
  showProduced(["real.csv"]);`);
chk("a claimed file missing from disk is not listed",
    d.body.innerHTML.includes("never_written.docx"), false);
chk("the file that exists still is",
    d.body.innerHTML.includes("real.csv"), true);

console.log(bad ? `\n${bad} failed` : "\n11 passed, 0 failed");
process.exit(bad ? 1 : 0);
