/* The runs table sorts and filters in the page. It is a report, not a
   dashboard, so this is plain column sorting rather than anything clever. */
function wireAdminTable() {
  const table = $("adm-runs"), q = $("adm-q");
  if (!table) return;
  const rows = () => [...table.querySelectorAll("tr")].slice(1);

  if (q) q.oninput = () => {
    const needle = q.value.trim().toLowerCase();
    rows().forEach(r => {
      r.style.display = !needle || r.textContent.toLowerCase().includes(needle)
        ? "" : "none";
    });
  };

  let lastCol = -1, asc = true;
  table.querySelectorAll("th[data-col]").forEach(th => {
    const sort = () => {
      const col = +th.dataset.col;
      asc = col === lastCol ? !asc : true;
      lastCol = col;
      const sorted = rows().sort((x, y) => {
        const a = x.cells[col]?.textContent.trim() || "";
        const b = y.cells[col]?.textContent.trim() || "";
        // numeric where both sides are numbers, text otherwise
        const na = parseFloat(a), nb = parseFloat(b);
        const cmp = (!isNaN(na) && !isNaN(nb) && /^[\d.]+$/.test(a)
                     && /^[\d.]+$/.test(b))
          ? na - nb : a.localeCompare(b, undefined, { numeric: true });
        return asc ? cmp : -cmp;
      });
      sorted.forEach(r => table.appendChild(r));
      table.querySelectorAll("th").forEach(h =>
        h.setAttribute("aria-sort", "none"));
      th.setAttribute("aria-sort", asc ? "ascending" : "descending");
    };
    th.onclick = sort;
    th.onkeydown = (e) => {
      if (e.key === "Enter" || e.key === " ") { e.preventDefault(); sort(); }
    };
  });
}

function ago(ts) {
  if (!ts) return "—";
  const s = Math.max(0, Date.now()/1000 - ts);
  if (s < 60) return Math.floor(s) + "s ago";
  if (s < 3600) return Math.floor(s/60) + "m ago";
  if (s < 86400) return Math.floor(s/3600) + "h ago";
  return Math.floor(s/86400) + "d ago";
}

async function loadAdmin() {
  $("left-title").textContent = "This instance";
  $("right-title").textContent = "Every team";
  $("right-tag").textContent = "";
  try {
    const a = await (await api("/api/admin/overview")).json();
    const s = a.stats;
    $("chat").innerHTML = `
      <div class="kpis">
        <div class="kpi"><div class="n">${s.users}</div><div class="l">users</div></div>
        <div class="kpi"><div class="n">${s.teams}</div><div class="l">teams</div></div>
        <div class="kpi"><div class="n">${s.runs}</div><div class="l">runs</div></div>
        <div class="kpi live"><div class="n">${s.running_now}</div><div class="l">running now</div></div>
        <div class="kpi"><div class="n">${s.runs_24h}</div><div class="l">runs 24h</div></div>
      </div>
      ${(a.lockouts || []).length ? `
      <h4 class="admh">Locked out now</h4>
      <table class="adm"><tr><th>what</th><th>kind</th><th>failed tries</th>
        <th>unlocks in</th></tr>
      ${a.lockouts.map(l => `<tr><td>${esc(l.bucket)}</td><td>${esc(l.kind)}</td>
        <td>${l.fails}</td><td>${Math.ceil(l.seconds_left / 60)} min</td></tr>`)
        .join("")}</table>` : ""}
      <h4 class="admh">Users</h4>
      <table class="adm"><tr><th>user</th><th>role</th><th>teams</th><th>runs</th><th>last seen</th></tr>
      ${a.users.map(u => `<tr><td>${esc(u.username)}</td>
        <td>${u.is_admin ? "admin" : "user"}</td><td>${u.teams}</td>
        <td>${u.runs}</td><td>${ago(u.last_login)}</td></tr>`).join("")}</table>
      <h4 class="admh">Recent runs
        <input id="adm-q" class="adm-q" type="search" placeholder="filter runs"
               aria-label="Filter runs">
      </h4>
      <table class="adm" id="adm-runs"><tr>
        ${["when","user","team","status","agents","request"]
          .map((h, i) => `<th data-col="${i}" tabindex="0" role="button"
               aria-label="Sort by ${h}">${h}</th>`).join("")}</tr>
      ${a.runs.map(r => `<tr><td>${ago(r.created)}</td><td>${esc(r.owner||"—")}</td>
        <td>${esc(r.team||"—")}</td>
        <td><span class="pill-s ${esc(r.status||"done")}">${esc(r.status||"done")}</span></td>
        <td>${r.agent_calls||0}</td><td>${esc((r.message||"").slice(0,70))}</td></tr>`).join("")
        || `<tr><td colspan="6" style="color:var(--faint)">no runs yet</td></tr>`}</table>`;

    wireAdminTable();
    $("right").innerHTML = a.teams.map(t => `
      <div class="card">
        <h3>${esc(t.name)} <span class="tag">${esc(t.owner||"—")}</span></h3>
        <div class="role">${t.agents.length} agents · ${t.runs} runs · created ${ago(t.created)}
          ${t.last_run ? " · last run " + ago(t.last_run) : ""}</div>
        ${t.agents.map(ag => `<div style="margin-top:6px">
            <strong style="font-size:13px">${esc(ag.name)}</strong>
            <span class="role">${esc(ag.role||"")}</span><br>
            ${(ag.toolsets||[]).map(x=>`<span class="tool">${esc(x)}</span>`).join("")}
            ${(ag.skills||[]).map(x=>`<span class="tool" style="background:#2a2440;border-color:#413a60;color:#c9bbe8">${esc(x)}</span>`).join("")}
            ${ag.reasoning?`<span class="tag">${esc(ag.reasoning)}</span>`:""}
          </div>`).join("")}
      </div>`).join("") || `<div class="empty">No teams on this instance yet.</div>`;

    const m = a.mirror;
    $("buildnote").textContent = m.enabled
      ? `Multica mirror: ${m.cli_found ? "on" : "CLI not found"} · sent ${m.sent}${m.last_error ? " · " + m.last_error : ""}`
      : "Multica mirror off — this view is complete without it.";
    $("buildbar").style.display = "flex";
    $("btn-create").style.display = "none";
    $("btn-reset").style.display = "none";
  } catch (e) {
    $("chat").innerHTML = `<div class="issue error">${esc(e.message)}</div>`;
  }
}
