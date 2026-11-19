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
        liveOnEvent(ev);      // says the useful ones aloud, if live is on
        if (ev.kind === "delegate" && ev.to) crewActive(ev.to);
        if (ev.kind === "manages") crewActive(ev.agent);
        if (ev.kind === "agent_result") crewFinished(ev.agent, false);
        if (ev.kind === "error" && ev.agent) crewFinished(ev.agent, true);
        if (ev.kind === "final") { ph.textContent = ev.text; crewActive(null); }
        if (ev.kind === "error" && ph.textContent === "working…") ph.textContent = "Error: " + ev.text;
        if (ev.kind === "run_started") {
          producedBy.clear();            // attribution is per run
          lastRunId = ev.run_id;
          runFailed = false;
          $("runnote").textContent = "run " + ev.run_id;
          $("btn-retry").style.display = "none";
        }
        if (ev.kind === "error") runFailed = true;
        // What the run actually left behind, offered where the person is
        // looking. Without this the only way to collect a team's output was
        // to open the folder on disk.
        if (ev.kind === "produced") noteProduced(ev.agent, ev.files);
        if (ev.kind === "files_produced" && ev.files && ev.files.length) {
          showProduced(ev.files);
        }
        addEvent(ev);
      }
    }
    if (ph.textContent === "working…") ph.textContent = "(no final answer returned)";
  } catch (e) { ph.textContent = "Run failed: " + e.message; runFailed = true; }
  finally {
    runBusy = false;
    // The panel listed what was there when the run began, so a successful
    // run looked like it had produced nothing at all.
    if (typeof loadFiles === "function") loadFiles();
    // Finished work is banked, so a retry only re-runs what never completed.
    if (runFailed && lastRunId) $("btn-retry").style.display = "";
    clearInterval(runTimer);
    tickRunStat();
  }
}

/* Who made what. The orchestrator attributes each file to the agent whose
   turn created it; anything left over (the supervisor's own writes, or a
   file produced before attribution existed) is shown under the team. */
const producedBy = new Map();      // agent -> [{name, bytes}]

function noteProduced(agent, files) {
  if (!agent || !files || !files.length) return;
  const have = producedBy.get(agent) || [];
  for (const f of files) {
    if (!have.some(x => x.name === f.name)) have.push(f);
  }
  producedBy.set(agent, have);
}

function dlHref(team, name) {
  return `/api/teams/${encodeURIComponent(team)}`
       + `/workspace/file/${encodeURIComponent(name)}`;
}

const FILE_MARK = {
  xlsx: "xls", xls: "xls", csv: "csv", docx: "doc", doc: "doc", pdf: "pdf",
  md: "md", txt: "txt", json: "json", html: "html", pptx: "ppt",
};

function fileRow(team, f) {
  const ext = (f.name.split(".").pop() || "").toLowerCase();
  const mark = FILE_MARK[ext] || "file";
  const size = typeof f.bytes === "number" ? fmtBytes(f.bytes) : "";
  return `<a class="deliv-file" download="${esc(f.name)}"
             href="${dlHref(team, f.name)}" title="Download ${esc(f.name)}">
            <span class="mark">${esc(mark)}</span>
            <span class="nm">${esc(f.name)}</span>
            <span class="sz">${esc(size)}</span>
          </a>`;
}

/* Rendered once the run ends, so the card shows the finished set rather than
   growing a line at a time. `all` is the end-of-run diff, which is the
   authority on what exists; attribution only decides how it is grouped. */
function showProduced(names) {
  const team = typeof activeTeam === "string" ? activeTeam : "";
  if (!team || !names || !names.length) return;
  const left = new Set(names);
  const groups = [];
  for (const [agent, files] of producedBy) {
    const mine = files.filter(f => left.has(f.name));
    if (!mine.length) continue;
    mine.forEach(f => left.delete(f.name));
    groups.push({ agent, files: mine });
  }
  if (left.size) {
    groups.push({ agent: "", files: [...left].map(n => ({ name: n })) });
  }
  const blocks = groups.map(g => `
    <div class="deliv-group">
      <div class="deliv-who">
        ${g.agent ? figure(g.agent, { size: 26 })
                  : `<span class="deliv-anon"></span>`}
        <span class="deliv-name">${esc(g.agent || "the team")}</span>
        <span class="deliv-count">${g.files.length} file${
          g.files.length === 1 ? "" : "s"}</span>
      </div>
      <div class="deliv-files">${g.files.map(f => fileRow(team, f)).join("")}</div>
    </div>`).join("");
  $("chat").insertAdjacentHTML("beforeend",
    `<div class="msg system"><div class="delivery">
       <div class="deliv-head">Delivered</div>${blocks}</div></div>`);
  $("chat").scrollTop = $("chat").scrollHeight;
}


function addEvent(ev) {
  if (["run_started", "run_finished"].includes(ev.kind)) return;
  runEvents.push(ev);
  tickRunStat();
  if (picked && ev.agent !== picked && ev.to !== picked) return;  // filtered out
  $("right").insertAdjacentHTML("beforeend", evHtml(ev));
  // the listener is delegated and installed once, so this is cheap and makes
  // a row that streams in before the first full render clickable too
  wireTraceRows();
  $("right").scrollTop = $("right").scrollHeight;
}
