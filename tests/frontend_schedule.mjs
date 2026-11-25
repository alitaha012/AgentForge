import fs from "node:fs";
import { JSDOM } from "jsdom";

const ROOT = process.argv[2] || "frontend";
let pass = 0, fail = 0;

function check(what, got, want) {
  const ok = JSON.stringify(got) === JSON.stringify(want);
  if (ok) { pass++; console.log(`  [PASS] ${what}`); }
  else { fail++; console.log(`  [FAIL] ${what}\n         want ${JSON.stringify(want)}\n          got ${JSON.stringify(got)}`); }
}

const html = `<!doctype html><div id="runbar">
  <button id="btn-schedule">Schedule</button>
  <div class="pop" id="schedule-pop" hidden>
    <input type="checkbox" id="sched-enabled">
    <input type="number" id="sched-hour">
    <input type="number" id="sched-minute">
    <div id="sched-days">
      <label><input type="checkbox" value="0"></label>
      <label><input type="checkbox" value="1"></label>
      <label><input type="checkbox" value="2"></label>
      <label><input type="checkbox" value="3"></label>
      <label><input type="checkbox" value="4"></label>
      <label><input type="checkbox" value="5"></label>
      <label><input type="checkbox" value="6"></label>
    </div>
    <textarea id="sched-message"></textarea>
    <span id="sched-note"></span>
    <button id="sched-save">Save schedule</button>
  </div>
</div>`;

const dom = new JSDOM(html, { url: "http://localhost", runScripts: "dangerously" });
const { window } = dom;

function inject(code) {
  const el = window.document.createElement("script");
  el.textContent = code;
  window.document.body.appendChild(el);
}
function ev(expr) {
  inject("window.__v = (" + expr + ")");
  return window.__v;
}

window.$ = (id) => window.document.getElementById(id);

let jpatchCalls = [];
let jpatchResponse = { ok: true, schedule: {} };
window.activeTeam = null;
window.runSpec = null;
window.jpatch = async (path, body) => {
  jpatchCalls.push({ path, body });
  if (jpatchResponse instanceof Error) throw jpatchResponse;
  return jpatchResponse;
};
let togglePopCalls = [];
window.togglePop = (...args) => { togglePopCalls.push(args); };

inject(fs.readFileSync(ROOT + "/js/features/teams.js", "utf8"));

const { scheduleFromForm, fillScheduleForm, openSchedulePop, saveSchedule } = window;

async function tick() { await new Promise(res => setTimeout(res, 0)); }


console.log("\n=== reading the schedule form into a payload ===");

{
  window.$("sched-enabled").checked = true;
  window.$("sched-hour").value = "8";
  window.$("sched-minute").value = "30";
  window.document.querySelectorAll("#sched-days input")[1].checked = true; // Tue
  window.document.querySelectorAll("#sched-days input")[3].checked = true; // Thu
  window.$("sched-message").value = "  good morning team  ";
  check("the form reads back as a Schedule payload",
    ev("scheduleFromForm()"),
    { enabled: true, hour: 8, minute: 30, days: [1, 3], message: "good morning team" });
}

{
  window.$("sched-enabled").checked = false;
  window.$("sched-hour").value = "0";
  window.$("sched-minute").value = "0";
  window.document.querySelectorAll("#sched-days input").forEach(el => el.checked = false);
  window.$("sched-message").value = "";
  check("no days checked falls back to every day, not an empty schedule",
    ev("scheduleFromForm()").days, [0, 1, 2, 3, 4, 5, 6]);
}


console.log("\n=== populating the form from a fetched schedule ===");

{
  ev('fillScheduleForm({enabled: true, hour: 7, minute: 15, days: [0, 2, 4], message: "hi"})');
  check("enabled checkbox reflects the schedule",
    window.$("sched-enabled").checked, true);
  check("hour field reflects the schedule",
    window.$("sched-hour").value, "7");
  check("minute field reflects the schedule",
    window.$("sched-minute").value, "15");
  check("message field reflects the schedule",
    window.$("sched-message").value, "hi");
  const checkedDays = [...window.document.querySelectorAll("#sched-days input:checked")]
    .map(el => Number(el.value));
  check("only the schedule's own days are checked",
    checkedDays, [0, 2, 4]);
}

{
  ev("fillScheduleForm(null)");
  check("a missing schedule (new team) fills in sensible defaults",
    window.$("sched-enabled").checked, false);
  check("...defaulting to every day checked",
    [...window.document.querySelectorAll("#sched-days input:checked")].length, 7);
  check("...defaulting to 7:00",
    [window.$("sched-hour").value, window.$("sched-minute").value], ["7", "0"]);
}


console.log("\n=== opening the popover ===");

{
  window.activeTeam = null;
  togglePopCalls = [];
  ev("openSchedulePop()");
  check("opening with no active team does nothing",
    togglePopCalls.length, 0);
}

{
  window.activeTeam = "t1";
  window.runSpec = { schedule: { enabled: true, hour: 9, minute: 0, days: [1], message: "m" } };
  togglePopCalls = [];
  ev("openSchedulePop()");
  check("opening with an active team fills the form from runSpec.schedule",
    window.$("sched-hour").value, "9");
  check("...and toggles the popover open",
    togglePopCalls.length, 1);
}


console.log("\n=== saving the schedule ===");

{
  window.activeTeam = "t1";
  window.runSpec = {};
  jpatchCalls = [];
  jpatchResponse = { ok: true, schedule: { enabled: true, hour: 8, minute: 30, days: [1, 3], message: "good morning team" } };
  window.$("sched-enabled").checked = true;
  window.$("sched-hour").value = "8";
  window.$("sched-minute").value = "30";
  window.document.querySelectorAll("#sched-days input")[1].checked = true;
  window.document.querySelectorAll("#sched-days input")[3].checked = true;
  window.$("sched-message").value = "good morning team";
  await ev("saveSchedule()");
  await tick();
  check("saving PATCHes the team's own schedule endpoint",
    jpatchCalls.map(c => c.path), ["/api/teams/t1/schedule"]);
  check("...with the form's payload",
    jpatchCalls[0].body,
    { enabled: true, hour: 8, minute: 30, days: [1, 3], message: "good morning team" });
  check("the in-memory spec is updated with the server's response",
    window.runSpec.schedule, jpatchResponse.schedule);
  check("a confirmation note is shown",
    window.$("sched-note").textContent, "Saved.");
}

{
  window.activeTeam = "t1";
  jpatchCalls = [];
  jpatchResponse = Object.assign(new Error("Team not found (404)"), {});
  await ev("saveSchedule()");
  await tick();
  check("a failed save shows the error instead of a silent failure",
    window.$("sched-note").textContent, "Team not found (404)");
  check("a failed save re-enables the Save button",
    window.$("sched-save").disabled, false);
}

{
  window.activeTeam = null;
  jpatchCalls = [];
  await ev("saveSchedule()");
  check("saving with no active team does nothing",
    jpatchCalls.length, 0);
}


console.log(`\n${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
