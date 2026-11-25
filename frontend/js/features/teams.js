function renderCrew(spec, activeName) {
  if (!spec) {
    $("crew").innerHTML = `<div class="crew-empty">No agents yet.</div>`;
    return;
  }
  const sup = { name: spec.main_agent.name, role: spec.main_agent.goal, manages: [] };
  const managed = new Set((spec.sub_agents || []).flatMap(a => a.manages || []));
  const tops = (spec.sub_agents || []).filter(a => !managed.has(a.name));
  const rest = (spec.sub_agents || []).filter(a => managed.has(a.name));
  const mark = (a) => figureCard(a, {
    lead: !!(a.manages && a.manages.length),
    state: a.name === activeName ? "active" : "",
  });
  $("crew").innerHTML =
    figureCard(sup, { lead: true, state: activeName === sup.name ? "active" : "" }) +
    `<span class="conn"></span>` +
    tops.map(mark).join("") +
    (rest.length ? `<span class="conn"></span>` + rest.map(mark).join("") : "");
  wireCrew();
}

async function loadRunCrew() {
  if (!activeTeam) { renderCrew(null); runSpec = null; return; }
  try {
    const t = await (await api(`/api/teams/${activeTeam}`)).json();
    runSpec = t.spec;
    renderCrew(runSpec);
    $("right-tag").textContent =
      `${(runSpec.sub_agents || []).length + 1} agents`;
  } catch { renderCrew(null); }
}

function fillTeams(teams) {
  const sel = $("teamsel");
  sel.innerHTML = teams.length
    ? teams.map(t => `<option value="${t.id}">${esc(t.name)} · ${esc(t.runtime)}</option>`).join("")
    : `<option value="">no teams yet</option>`;
  const had = activeTeam;
  if (teams.length && !activeTeam) activeTeam = teams[0].id;
  if (activeTeam) sel.value = activeTeam;
  if (mode === "run" && activeTeam && activeTeam !== had) loadRunCrew();
}

async function exportTeam() {
  if (!activeTeam) return;
  const t = await (await api(`/api/teams/${activeTeam}`)).json();
  const blob = new Blob([JSON.stringify(t.spec, null, 2)], { type: "application/json" });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob); a.download = `${t.name}.json`; a.click();
}

function scheduleFromForm() {
  const days = [...document.querySelectorAll("#sched-days input:checked")]
    .map(el => Number(el.value));
  return {
    enabled: $("sched-enabled").checked,
    hour: Number($("sched-hour").value) || 0,
    minute: Number($("sched-minute").value) || 0,
    days: days.length ? days : [0, 1, 2, 3, 4, 5, 6],
    message: $("sched-message").value.trim(),
  };
}

function fillScheduleForm(schedule) {
  const s = schedule || {};
  $("sched-enabled").checked = !!s.enabled;
  $("sched-hour").value = s.hour ?? 7;
  $("sched-minute").value = s.minute ?? 0;
  const days = new Set((s.days && s.days.length) ? s.days : [0, 1, 2, 3, 4, 5, 6]);
  document.querySelectorAll("#sched-days input").forEach(el => {
    el.checked = days.has(Number(el.value));
  });
  $("sched-message").value = s.message || "";
  $("sched-note").textContent = "";
}

function openSchedulePop() {
  if (!activeTeam) return;
  fillScheduleForm((runSpec || {}).schedule);
  togglePop($("schedule-pop"), $("btn-schedule"));
}

async function saveSchedule() {
  if (!activeTeam) return;
  const btn = $("sched-save");
  btn.disabled = true;
  $("sched-note").textContent = "Saving…";
  try {
    const body = scheduleFromForm();
    const res = await jpatch(`/api/teams/${activeTeam}/schedule`, body);
    if (runSpec) runSpec.schedule = res.schedule;
    $("sched-note").textContent = "Saved.";
  } catch (e) {
    $("sched-note").textContent = e.message;
  } finally {
    btn.disabled = false;
  }
}

let armedTeam = null;
