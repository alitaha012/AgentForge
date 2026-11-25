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
    + `<td>${esc((r.message || "").slice(0, 70))}</td>`
    + `<td>${stopBtn}</td></tr>`;
}

let dashPollTimer = 0;
let dashOpenRun = null;

function dashStop() {
  clearTimeout(dashPollTimer);
  dashPollTimer = 0;
  dashOpenRun = null;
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
  wireAdminTable();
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
    panel.innerHTML = dashTraceHtml(data.trace || []);
  } catch (e) {
    panel.innerHTML = `<div class="issue error">${esc(e.message)}</div>`;
  }
}

function openRunTrace(runId) {
  dashOpenRun = runId;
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
  if (shouldPollRuns(runs) || openRunning) {
    dashPollTimer = setTimeout(dashboardTick, 2500);
  } else {
    dashPollTimer = 0;
  }
}

async function loadDashboard() {
  dashOpenRun = null;
  await dashboardTick();
}
