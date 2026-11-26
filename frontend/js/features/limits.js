// Run limits: how long a run may take and how much it may spend before it
// stops with a clear message. 0 on a field means "use the server default".

const LIMIT_FIELDS = [
  { id: "lim-seconds", key: "max_run_seconds", label: "Time (seconds)", hint: "Longest a run may take." },
  { id: "lim-calls",   key: "max_model_calls", label: "Model calls", hint: "Most model calls in one run, a guard against loops." },
  { id: "lim-tokens",  key: "max_run_tokens",  label: "Tokens", hint: "Input plus output tokens in one run." },
  { id: "lim-cost",    key: "max_run_cost_usd", label: "Cost (USD)", hint: "Only counts when the model reports a cost." },
];

function limitsNote(text) { $("lim-note").textContent = text || ""; }

function renderLimits(data) {
  const box = $("lim-fields");
  box.textContent = "";
  LIMIT_FIELDS.forEach(f => {
    const row = el("label", "", "label");
    row.append(el("span", f.label));
    const input = el("input");
    input.id = f.id; input.type = "number"; input.min = "0";
    input.step = f.key === "max_run_cost_usd" ? "0.01" : "1";
    input.value = String((data.set || {})[f.key] || 0);
    row.append(input);
    const dflt = (data.defaults || {})[f.key];
    row.append(el("div", `${f.hint} Default: ${dflt ? dflt : "no limit"}.`, "label"));
    box.append(row);
  });
  $("lim-save").disabled = !activeTeam;
}

function loadLimits() {
  if (!activeTeam) { renderLimits({}); return Promise.resolve(); }
  return api(`/api/teams/${activeTeam}/limits`).then(r => r.json()).then(renderLimits);
}

function saveLimits() {
  if (!activeTeam) return;
  const body = {};
  LIMIT_FIELDS.forEach(f => { body[f.key] = Number($(f.id).value) || 0; });
  api(`/api/teams/${activeTeam}/limits`, {
    method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  }).then(r => r.ok ? r.json() : r.json().then(e => Promise.reject(new Error(e.detail || "Could not save"))))
    .then(d => { renderLimits(d); limitsNote("Saved. This is kept as a version of the team."); })
    .catch(e => limitsNote(String(e.message || e)));
}

function openLimitsPop() {
  limitsNote("");
  loadLimits();
  togglePop($("limits-pop"), $("btn-limits"));
}
