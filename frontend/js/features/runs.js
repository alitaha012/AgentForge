/* Several agents work at once now, so "who is active" is a set rather than a
   single name: highlighting one used to un-highlight everyone else, which
   during a parallel round meant the crew strip showed one worker busy and
   its siblings idle. */
const working = new Set();

function paintCrew() {
  document.querySelectorAll(".fig-wrap").forEach(el => {
    const on = working.has(el.dataset.agent);
    el.classList.toggle("active", on);
    const f = el.querySelector(".figure");
    if (f) { f.classList.toggle("talking", on); f.classList.toggle("idle", !on); }
    // Never colour alone: say which state this is.
    const w = el.querySelector(".state-word");
    if (w) {
      w.textContent = on ? "working"
        : el.classList.contains("failed") ? "failed"
        : el.classList.contains("done") ? "done" : "";
    }
  });
}

function crewActive(name) {
  if (name === null) working.clear(); else working.add(name);
  paintCrew();
}

function crewFinished(name, failed) {
  working.delete(name);
  document.querySelectorAll(`.fig-wrap[data-agent="${CSS.escape(name)}"]`)
    .forEach(el => {
      el.classList.add(failed ? "failed" : "done");
    });
  paintCrew();
}

/* the trace, filtered to whichever agent you opened */
function runStatHtml() {
  if (!runBusy) return "";
  const s = Math.round((Date.now() - runStart) / 1000);
  const agents = new Set(runEvents.filter(e => e.agent).map(e => e.agent)).size;
  const last = runEvents.length ? runEvents[runEvents.length - 1] : null;
  const doing = last ? `${last.kind}${last.agent ? " · " + last.agent : ""}` : "starting";
  return `<div class="runstat ${s > 240 ? "over" : ""}"><span class="spin"></span>
      ${s}s · ${runEvents.length} steps · ${agents} agents working · ${esc(doing)}</div>`;
}

function tickRunStat() {
  const el = document.querySelector(".runstat");
  if (el) el.outerHTML = runStatHtml();
}

/* ---------------------------------------------------------------- run mode */
async function sendRun(text) {
  if (!activeTeam) { bubble("system", "No team selected."); return; }
  bubble("you", text, "me");
  return streamRun(`/api/teams/${activeTeam}/run`, { message: text });
}

/* One reader for both a fresh run and a resumed one: a retry streams exactly
   the same events, minus the steps it inherited. */
async function streamRun(url, body) {
  const ph = bubble("team", "working…");
  runEvents = []; runStart = Date.now(); runBusy = true;
  working.clear();
  document.querySelectorAll(".fig-wrap").forEach(el =>
    el.classList.remove("done", "failed", "active"));
  paintCrew();
  clearInterval(runTimer);
  runTimer = setInterval(tickRunStat, 1000);
  renderTrace();
  try {
    const res = await api(url, {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body || {})
    });
    const reader = res.body.getReader(), dec = new TextDecoder();
    let buf = "";
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buf += dec.decode(value, { stream: true });
      const parts = buf.split("\n\n"); buf = parts.pop();
      for (const p of parts) {
        const line = p.split("\n").find(l => l.startsWith("data: "));
        if (!line) continue;
        const ev = JSON.parse(line.slice(6));
        speakEvent(ev);
        if (ev.kind === "delegate" && ev.to) crewActive(ev.to);
        if (ev.kind === "manages") crewActive(ev.agent);
        if (ev.kind === "agent_result") crewFinished(ev.agent, false);
        if (ev.kind === "error" && ev.agent) crewFinished(ev.agent, true);
        if (ev.kind === "final") { ph.textContent = ev.text; crewActive(null); }
        if (ev.kind === "error" && ph.textContent === "working…") ph.textContent = "Error: " + ev.text;
        if (ev.kind === "run_started") {
          lastRunId = ev.run_id;
          runFailed = false;
          $("runnote").textContent = "run " + ev.run_id;
          $("btn-retry").style.display = "none";
        }
        if (ev.kind === "error") runFailed = true;
        addEvent(ev);
      }
    }
    if (ph.textContent === "working…") ph.textContent = "(no final answer returned)";
  } catch (e) { ph.textContent = "Run failed: " + e.message; runFailed = true; }
  finally {
    runBusy = false;
    // Finished work is banked, so a retry only re-runs what never completed.
    if (runFailed && lastRunId) $("btn-retry").style.display = "";
    clearInterval(runTimer);
    tickRunStat();
  }
}

function addEvent(ev) {
  if (["run_started", "run_finished"].includes(ev.kind)) return;
  runEvents.push(ev);
  tickRunStat();
  if (picked && ev.agent !== picked && ev.to !== picked) return;  // filtered out
  $("right").insertAdjacentHTML("beforeend", evHtml(ev));
  $("right").scrollTop = $("right").scrollHeight;
}
