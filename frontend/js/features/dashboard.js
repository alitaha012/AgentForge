function shouldPollRuns(runs) {
  return (runs || []).some(r => r.status === "running");
}

function runDuration(run, nowSeconds) {
  if (!run) return 0;
  const now = nowSeconds == null ? Date.now() / 1000 : nowSeconds;
  const end = run.finished || now;
  return Math.max(0, Math.round(end - (run.created || now)));
}

function fmtDuration(seconds) {
  const s = Math.max(0, Math.round(seconds || 0));
  if (s < 60) return `${s}s`;
  if (s < 3600) return `${Math.floor(s / 60)}m ${s % 60}s`;
  return `${Math.floor(s / 3600)}h ${Math.floor((s % 3600) / 60)}m`;
}

function fmtTokenCount(n) {
  const v = Number(n) || 0;
  if (v >= 1_000_000) return `${(v / 1_000_000).toFixed(1)}M`;
  if (v >= 1000) return `${(v / 1000).toFixed(1)}K`;
  return `${v}`;
}

function fmtRunCost(r) {
  const tokens = (Number(r.input_tokens) || 0) + (Number(r.output_tokens) || 0);
  if (!tokens) return "—";
  const cost = Number(r.estimated_cost_usd) || 0;
  const known = r.cost_status && r.cost_status !== "unknown";
  return `${fmtTokenCount(tokens)} tok`
    + (known && cost > 0 ? ` · $${cost.toFixed(2)}` : "");
}

function traceRowToEvent(row) {
  return { kind: row.kind, agent: row.agent, text: row.detail, ts: row.ts };
}

function dashTraceHtml(rows) {
  if (!rows || !rows.length) {
    return `<div class="empty">Nothing recorded for this run yet.</div>`;
  }
  return rows.map(traceRowToEvent).map(ev => `<div class="ev ${esc(ev.kind)}">`
    + `<div class="k">${esc(ev.kind)}${ev.agent ? " · " + esc(ev.agent) : ""}</div>`
    + `${esc((ev.text || "").slice(0, 300))}</div>`).join("");
}

function dashRowHtml(r) {
  const stopBtn = r.status === "running"
    ? `<button type="button" class="dash-stop" data-stop="${esc(r.id)}">Stop</button>`
    : "";
  return `<tr data-run="${esc(r.id)}">`
    + `<td>${ago(r.created)}</td>`
    + `<td>${esc(r.team_name || "—")}</td>`
    + `<td><span class="pill-s ${esc(r.status || "done")}">${esc(r.status || "done")}</span></td>`
    + `<td>${fmtDuration(runDuration(r))}</td>`
    + `<td>${r.agent_calls || 0}</td>`
    + `<td>${esc(fmtRunCost(r))}</td>`
    + `<td>${r.replay_of ? "↻ " : ""}${esc((r.message || "").slice(0, 70))}</td>`
    + `<td>${stopBtn}<input type="checkbox" class="cmp-pick" data-pick="${esc(r.id)}"`
    + ` aria-label="Select this run to compare"${dashPicked.includes(r.id) ? " checked" : ""}></td></tr>`;
}

let dashPollTimer = 0;
let dashOpenRun = null;
let dashRuns = [];
let dashPicked = [];       // up to two run ids ticked for comparing
let dashCompare = null;    // {a, b} while a comparison is on screen
let dashDraft = { runId: "", open: false, message: "", version: "", versions: null };

function cmpClip(text, n) {
  const t = String(text || "").replace(/\s+/g, " ").trim();
  return t.length > n ? t.slice(0, n - 1) + "…" : t;
}

function cmpRow(label, a, b) {
  const changed = String(a) !== String(b);
  return `<tr class="${changed ? "cmp-changed" : ""}"><th scope="row">${esc(label)}</th>`
    + `<td class="num">${esc(a)}</td><td class="num">${esc(b)}</td></tr>`;
}

function cmpCost(m) { return m.cost_usd ? `$${Number(m.cost_usd).toFixed(2)}` : "—"; }
function cmpVersion(m) { return m.spec_version ? `v${m.spec_version}` : "—"; }

// What changed between two runs: figures, steps only one of them took, and
// the two answers line by line. Everything is text, never markup.
function dashCompareHtml(d) {
  const A = d.a, B = d.b;
  const figures = [
    cmpRow("status", A.status, B.status),
    cmpRow("duration", fmtDuration(A.duration_s), fmtDuration(B.duration_s)),
    cmpRow("agent calls", A.agent_calls, B.agent_calls),
    cmpRow("tokens", fmtTokenCount(A.tokens), fmtTokenCount(B.tokens)),
    cmpRow("cost", cmpCost(A), cmpCost(B)),
    cmpRow("team version", cmpVersion(A), cmpVersion(B)),
    cmpRow("request", cmpClip(A.message, 80), cmpClip(B.message, 80)),
  ].join("");
  const activity = (d.activity || []).map(x =>
    `<tr class="${x.a !== x.b ? "cmp-changed" : ""}"><td>${esc(x.agent)}</td>`
    + `<td>${esc(x.kind)}</td><td class="num">${x.a}</td><td class="num">${x.b}</td></tr>`).join("");
  const list = (items) => items && items.length
    ? `<ul class="cmp-list">${items.map(i => `<li>${esc(i)}</li>`).join("")}</ul>` : "";
  const diff = (d.answer_diff || []).map(l =>
    `<div class="${l.op === "+" ? "add" : l.op === "-" ? "del" : ""}">`
    + `${l.op === " " ? "&nbsp;" : esc(l.op)} ${esc(l.text)}</div>`).join("");
  const verdict = d.same_answer ? "The two answers are identical."
    : `The answers are ${Math.round((d.answer_similarity || 0) * 100)}% alike.`;
  return `<div class="cmp-panel">`
    + `<div class="cmp-verdict" role="status">${esc(verdict)}</div>`
    + (d.same_answer ? "" : `<div class="cmp-diff" aria-label="Difference between the answers">${diff}</div>`)
    + `<table><tr><th></th><th>Run A · ${esc(ago(A.created))}</th><th>Run B · ${esc(ago(B.created))}</th></tr>${figures}</table>`
    + (d.only_in_a && d.only_in_a.length ? `<div>Only in A</div>${list(d.only_in_a)}` : "")
    + (d.only_in_b && d.only_in_b.length ? `<div>Only in B</div>${list(d.only_in_b)}` : "")
    + (activity ? `<table><tr><th>agent</th><th>step</th><th>A</th><th>B</th></tr>${activity}</table>` : "")
    + `</div>`;
}

function dashActionsHtml(run) {
  const d = dashDraft;
  const open = d.open && d.runId === run.id;
  const versions = (d.versions || []).map(v =>
    `<option value="${v.version}"${String(v.version) === String(d.version) ? " selected" : ""}>`
    + `v${v.version} · ${esc(ago(v.created))}${v.note ? " · " + esc(cmpClip(v.note, 30)) : ""}</option>`).join("");
  return `<div class="dash-actions">`
    + `<button type="button" id="rp-now">Replay</button>`
    + `<button type="button" id="rp-edit" aria-expanded="${open}">Replay with changes…</button>`
    + `<span id="rp-note" class="label" role="status"></span></div>`
    + `<div class="dash-replay" id="rp-form"${open ? "" : " hidden"}>`
    + `<label for="rp-msg">Request</label>`
    + `<textarea id="rp-msg" maxlength="8000">${esc(d.message)}</textarea>`
    + `<label for="rp-ver">Team setup</label>`
    + `<select id="rp-ver"><option value="">Current setup</option>${versions}</select>`
    + `<div><button type="button" id="rp-go">Start replay</button></div></div>`;
}

function dashStop() {
  clearTimeout(dashPollTimer);
  dashPollTimer = 0;
  dashOpenRun = null;
  dashCompare = null;
}

async function fetchRuns() {
  return (await (await api("/api/runs")).json()).runs || [];
}

function renderDashboard(runs) {
  $("chat").innerHTML = `
    <h4 class="admh">Your runs
      <input id="adm-q" class="adm-q" type="search" placeholder="filter runs"
             aria-label="Filter runs">
    </h4>
    <table class="adm" id="adm-runs"><tr>
      ${["when", "team", "status", "duration", "agents", "cost", "request"]
        .map((h, i) => `<th data-col="${i}" tabindex="0" role="button"
             aria-label="Sort by ${h}">${h}</th>`).join("")}<th></th></tr>
    ${runs.map(dashRowHtml).join("")
      || `<tr><td colspan="8" style="color:var(--faint)">no runs yet</td></tr>`}</table>
    <div id="dash-trace" class="dash-trace" hidden></div>`;
  dashRuns = runs;
  dashPicked = dashPicked.filter(id => runs.some(r => r.id === id));
  const bar = document.createElement("div");
  bar.id = "cmp-bar";
  bar.className = "cmp-bar";
  bar.hidden = true;
  $("adm-runs").before(bar);
  wireAdminTable();
  wirePicks();
  document.querySelectorAll("#adm-runs tr[data-run]").forEach(tr => {
    tr.onclick = () => openRunTrace(tr.dataset.run);
  });
  document.querySelectorAll("#adm-runs [data-stop]").forEach(btn => {
    btn.onclick = (e) => {
      e.stopPropagation();
      stopRun(btn.dataset.stop, btn);
    };
  });
}

function drawCompareBar() {
  const bar = $("cmp-bar");
  if (!bar) return;
  bar.hidden = dashPicked.length === 0;
  bar.textContent = "";
  if (!dashPicked.length) return;
  const text = document.createElement("span");
  text.textContent = dashPicked.length === 1
    ? "Tick one more run to compare." : "Two runs selected.";
  bar.append(text);
  if (dashPicked.length === 2) {
    const go = document.createElement("button");
    go.type = "button";
    go.id = "cmp-go";
    go.textContent = "Compare";
    go.onclick = openCompare;
    bar.append(go);
  }
  const clear = document.createElement("button");
  clear.type = "button";
  clear.textContent = "Clear";
  clear.onclick = () => {
    dashPicked = [];
    document.querySelectorAll(".cmp-pick").forEach(c => { c.checked = false; });
    drawCompareBar();
  };
  bar.append(clear);
}

function wirePicks() {
  document.querySelectorAll(".cmp-pick").forEach(box => {
    box.onclick = (e) => {
      e.stopPropagation();
      const id = box.dataset.pick;
      dashPicked = dashPicked.filter(x => x !== id);
      if (box.checked) dashPicked.push(id);
      if (dashPicked.length > 2) dashPicked.shift();   // keep the latest two
      document.querySelectorAll(".cmp-pick").forEach(c => {
        c.checked = dashPicked.includes(c.dataset.pick);
      });
      drawCompareBar();
    };
  });
  drawCompareBar();
}

async function openCompare() {
  if (dashPicked.length !== 2) return;
  const created = id => (dashRuns.find(r => r.id === id) || {}).created || 0;
  const [a, b] = [...dashPicked].sort((x, y) => created(x) - created(y));
  dashOpenRun = null;
  dashCompare = { a, b };
  await renderCompare();
}

async function renderCompare() {
  const panel = $("dash-trace");
  if (!panel || !dashCompare) return;
  panel.hidden = false;
  try {
    const res = await api(`/api/runs/compare?a=${encodeURIComponent(dashCompare.a)}&b=${encodeURIComponent(dashCompare.b)}`);
    const data = await res.json();
    panel.innerHTML = data.a ? dashCompareHtml(data)
      : `<div class="issue error">${esc(data.detail || "Could not compare these runs.")}</div>`;
  } catch (e) {
    panel.innerHTML = `<div class="issue error">${esc(e.message)}</div>`;
  }
}

async function loadDraftVersions(run) {
  try {
    const data = await (await api(`/api/teams/${run.team_id}/versions`)).json();
    dashDraft.versions = data.versions || [];
  } catch {
    dashDraft.versions = [];
  }
}

function wireActions(run) {
  const note = t => { const n = $("rp-note"); if (n) n.textContent = t || ""; };
  const form = $("rp-form");
  $("rp-msg").oninput = e => { dashDraft.message = e.target.value; };
  $("rp-ver").onchange = e => { dashDraft.version = e.target.value; };
  $("rp-now").onclick = () => startReplay(run, false, note);
  $("rp-go").onclick = () => startReplay(run, true, note);
  $("rp-edit").onclick = async () => {
    const opening = form.hidden;
    form.hidden = !opening;
    $("rp-edit").setAttribute("aria-expanded", String(opening));
    dashDraft.open = opening;
    if (opening && dashDraft.runId !== run.id) {
      dashDraft = { runId: run.id, open: true, message: run.message || "", version: "", versions: null };
      $("rp-msg").value = dashDraft.message;
    }
    if (opening && dashDraft.versions === null) {
      await loadDraftVersions(run);
      renderOpenTrace(run.id);
    }
  };
}

async function startReplay(run, withChanges, note) {
  const body = {};
  if (withChanges) {
    const msg = $("rp-msg").value.trim();
    if (!msg) { note("Write a request to run."); return; }
    if (msg !== (run.message || "").trim()) body.message = msg;
    const v = $("rp-ver").value;
    if (v) body.version = Number(v);
  }
  $("rp-now").disabled = true;
  $("rp-go").disabled = true;
  note("Starting…");
  try {
    const res = await jpost(`/api/runs/${run.id}/replay`, body);
    if (!res.run_id) {
      note(res.detail || "Could not start the replay.");
      $("rp-now").disabled = false;
      $("rp-go").disabled = false;
      return;
    }
    dashDraft = { runId: "", open: false, message: "", version: "", versions: null };
    dashPicked = [run.id, res.run_id];       // ready to compare when it finishes
    dashCompare = null;
    dashOpenRun = res.run_id;
    clearTimeout(dashPollTimer);
    dashPollTimer = 0;
    await dashboardTick();
  } catch (e) {
    note(e.message);
    $("rp-now").disabled = false;
    $("rp-go").disabled = false;
  }
}

async function stopRun(runId, btn) {
  btn.disabled = true;
  btn.textContent = "Stopping…";
  try {
    const res = await jpost(`/api/runs/${runId}/cancel`);
    if (!res.ok) {
      btn.disabled = false;
      btn.textContent = "Stop";
      btn.title = res.detail || "Could not cancel this run.";
      return;
    }
  } catch (e) {
    btn.disabled = false;
    btn.textContent = "Stop";
    btn.title = e.message;
    return;
  }
  clearTimeout(dashPollTimer);
  dashPollTimer = 0;
  await dashboardTick();
}

async function renderOpenTrace(runId) {
  const panel = $("dash-trace");
  if (!panel) return;
  panel.hidden = false;
  try {
    const data = await (await api(`/api/runs/${runId}/trace`)).json();
    const run = dashRuns.find(r => r.id === runId);
    panel.innerHTML = (run ? dashActionsHtml(run) : "") + dashTraceHtml(data.trace || []);
    if (run) wireActions(run);
  } catch (e) {
    panel.innerHTML = `<div class="issue error">${esc(e.message)}</div>`;
  }
}

function openRunTrace(runId) {
  dashOpenRun = runId;
  dashCompare = null;
  renderOpenTrace(runId);
}

async function dashboardTick() {
  let runs = [];
  try {
    runs = await fetchRuns();
  } catch (e) {
    $("chat").innerHTML = `<div class="issue error">${esc(e.message)}</div>`;
    return;
  }
  renderDashboard(runs);
  const openRunning = dashOpenRun
    && runs.some(r => r.id === dashOpenRun && r.status === "running");
  if (dashOpenRun) await renderOpenTrace(dashOpenRun);
  else if (dashCompare) await renderCompare();
  if (shouldPollRuns(runs) || openRunning) {
    dashPollTimer = setTimeout(dashboardTick, 2500);
  } else {
    dashPollTimer = 0;
  }
}

async function loadDashboard() {
  dashOpenRun = null;
  dashCompare = null;
  await dashboardTick();
}
