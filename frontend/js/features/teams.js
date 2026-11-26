function renderCrew(spec, activeName) {
  if (!spec) {
    $("crew").innerHTML = `<div class="crew-empty">No agents yet.</div>`;
    if (typeof renderMap === "function") renderMap(null);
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
  if (typeof renderMap === "function") renderMap(spec);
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
    ? teams.map(t => `<option value="${t.id}">${esc(t.name)}${t.active === 0 ? " (off)" : ""}${t.role && t.role !== "owner" ? ` (shared · ${esc(t.role)})` : ""} · ${esc(t.runtime)}</option>`).join("")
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

function fillWebhookStatus(info) {
  const i = info || { enabled: false, configured: false, message: "" };
  $("whk-status").textContent = i.enabled
    ? "On — calls to its URL will run this team"
    : (i.configured ? "Off (a URL exists but is disabled)" : "Off — no URL generated yet");
  $("whk-message").value = i.message || "";
  $("whk-reveal").hidden = true;
  $("whk-note").textContent = "";
}

function fillDelivery(info) {
  const i = info || { url: "", configured: false, last: "" };
  $("dlv-url").value = i.url || "";
  $("dlv-reveal").hidden = true;
  $("dlv-note").textContent = "";
  $("dlv-status").textContent = i.configured
    ? (i.last ? `Last delivery: ${i.last}` : "On — results are sent when a run ends")
    : "Off — no delivery URL";
}

async function loadWebhookStatus() {
  if (!activeTeam) { fillWebhookStatus(null); fillDelivery(null); return; }
  try {
    fillWebhookStatus(await (await api(`/api/teams/${activeTeam}/webhook`)).json());
  } catch {
    fillWebhookStatus(null);
  }
  try {
    fillDelivery(await (await api(`/api/teams/${activeTeam}/webhook/delivery`)).json());
  } catch {
    fillDelivery(null);
  }
}

function showSecret(secret) {
  $("dlv-secret").value = secret;
  $("dlv-reveal").hidden = false;
}

async function saveDelivery() {
  if (!activeTeam) return;
  const btn = $("dlv-save");
  btn.disabled = true;
  $("dlv-note").textContent = "Saving…";
  try {
    const res = await jpatch(`/api/teams/${activeTeam}/webhook/delivery`,
                             { url: $("dlv-url").value.trim() });
    fillDelivery(res);
    if (res.secret) showSecret(res.secret);
    $("dlv-note").textContent = res.configured
      ? (res.secret ? "Saved. Copy the secret now — it won't be shown again." : "Saved.")
      : "Delivery turned off.";
  } catch (e) {
    $("dlv-note").textContent = e.message;
  } finally {
    btn.disabled = false;
  }
}

async function testDelivery() {
  if (!activeTeam) return;
  const btn = $("dlv-test");
  btn.disabled = true;
  $("dlv-note").textContent = "Sending…";
  try {
    const res = await jpost(`/api/teams/${activeTeam}/webhook/delivery/test`, {});
    $("dlv-note").textContent = res.ok ? `Test delivered (${res.detail}).`
                                       : `Test failed: ${res.detail}`;
  } catch (e) {
    $("dlv-note").textContent = e.message;
  } finally {
    btn.disabled = false;
  }
}

async function rotateDeliverySecret() {
  if (!activeTeam) return;
  const btn = $("dlv-rotate");
  btn.disabled = true;
  $("dlv-note").textContent = "Generating…";
  try {
    const res = await jpost(`/api/teams/${activeTeam}/webhook/delivery/rotate`, {});
    showSecret(res.secret);
    $("dlv-note").textContent = "Copy the new secret now — the old one no longer works.";
  } catch (e) {
    $("dlv-note").textContent = e.message;
  } finally {
    btn.disabled = false;
  }
}

function openWebhookPop() {
  if (!activeTeam) return;
  loadWebhookStatus();
  togglePop($("webhook-pop"), $("btn-webhook"));
}

async function rotateWebhook() {
  if (!activeTeam) return;
  const btn = $("whk-rotate");
  btn.disabled = true;
  $("whk-note").textContent = "Generating…";
  try {
    const res = await jpost(`/api/teams/${activeTeam}/webhook/rotate`, {});
    const url = `${location.origin}/api/teams/${activeTeam}/webhook/trigger`;
    $("whk-url").value = `curl -X POST "${url}" -H "Authorization: Bearer ${res.token}"`;
    $("whk-reveal").hidden = false;
    $("whk-status").textContent = "On — calls to its URL will run this team";
    $("whk-note").textContent = "Copy this now — the token is shown only this once.";
  } catch (e) {
    $("whk-note").textContent = e.message;
  } finally {
    btn.disabled = false;
  }
}

async function copyWebhookCommand() {
  try {
    await navigator.clipboard.writeText($("whk-url").value);
    $("whk-note").textContent = "Copied.";
  } catch {
    $("whk-url").select();
    $("whk-note").textContent = "Select-all and copy manually.";
  }
}

async function saveWebhookMessage() {
  if (!activeTeam) return;
  const btn = $("whk-save-msg");
  btn.disabled = true;
  $("whk-note").textContent = "Saving…";
  try {
    await jpatch(`/api/teams/${activeTeam}/webhook`, { message: $("whk-message").value.trim() });
    $("whk-note").textContent = "Saved.";
  } catch (e) {
    $("whk-note").textContent = e.message;
  } finally {
    btn.disabled = false;
  }
}

async function disableWebhook() {
  if (!activeTeam) return;
  const btn = $("whk-disable");
  btn.disabled = true;
  $("whk-note").textContent = "Disabling…";
  try {
    await jpost(`/api/teams/${activeTeam}/webhook/disable`, {});
    $("whk-status").textContent = "Off (a URL exists but is disabled)";
    $("whk-reveal").hidden = true;
    $("whk-note").textContent = "Disabled.";
  } catch (e) {
    $("whk-note").textContent = e.message;
  } finally {
    btn.disabled = false;
  }
}

let armedTeam = null;


function fillApprovals(info) {
  const gated = new Set((info && info.agents) || []);
  const names = ((runSpec || {}).sub_agents || []).map(a => a.name);
  const box = $("apr-list");
  box.textContent = "";
  for (const n of names) {
    const label = document.createElement("label");
    label.className = "ptt";
    const cb = document.createElement("input");
    cb.type = "checkbox";
    cb.value = n;
    cb.checked = gated.has(n);
    label.append(cb, document.createTextNode(n));
    box.append(label);
  }
  $("apr-status").textContent = names.length
    ? "Checked agents wait for your OK before they start"
    : "This team has no agents to gate";
  $("apr-note").textContent = "";
}

async function loadApprovals() {
  if (!activeTeam) { fillApprovals(null); return; }
  try {
    fillApprovals(await (await api(`/api/teams/${activeTeam}/approvals`)).json());
  } catch {
    fillApprovals(null);
  }
  try {
    const pending = (await (await api("/api/approvals/pending")).json()).approvals || [];
    for (const a of pending) {
      showApproval({ approval_id: a.id, agent: a.agent, text: a.instruction });
    }
  } catch { /* the card list is a convenience; the gate itself still holds */ }
}

function openApprovalPop() {
  if (!activeTeam) return;
  loadApprovals();
  togglePop($("approval-pop"), $("btn-approvals"));
}

async function saveApprovals() {
  if (!activeTeam) return;
  const btn = $("apr-save");
  btn.disabled = true;
  $("apr-note").textContent = "Saving…";
  try {
    const agents = [...$("apr-list").querySelectorAll("input:checked")].map(i => i.value);
    const res = await jpatch(`/api/teams/${activeTeam}/approvals`, { agents });
    $("apr-note").textContent = res.agents.length
      ? `Saved. ${res.agents.length} agent(s) need your OK.` : "Saved. No agent needs approval.";
  } catch (e) {
    $("apr-note").textContent = e.message;
  } finally {
    btn.disabled = false;
  }
}

function approvalCard(id) {
  return [...document.querySelectorAll(".approval")].find(c => c.dataset.id === id);
}

function showApproval(ev) {
  const id = ev.approval_id;
  if (!id || approvalCard(id)) return;
  const card = document.createElement("div");
  card.className = "msg system";
  const box = document.createElement("div");
  box.className = "approval delivery";
  box.dataset.id = id;
  const head = document.createElement("div");
  head.className = "deliv-head";
  head.textContent = `${ev.agent} is waiting for your OK`;
  const what = document.createElement("textarea");
  what.rows = 4;
  what.value = ev.text || "";
  what.setAttribute("aria-label", "Instruction this agent will receive (editable)");
  what.style.cssText = "width:100%;box-sizing:border-box";
  const why = document.createElement("input");
  why.type = "text";
  why.placeholder = "Reason (shown to the supervisor if you reject)";
  why.setAttribute("aria-label", "Reason");
  why.style.cssText = "width:100%;box-sizing:border-box;margin:4px 0";
  const msg = document.createElement("span");
  msg.className = "label";
  msg.setAttribute("role", "status");
  const ok = document.createElement("button");
  ok.type = "button"; ok.className = "row"; ok.textContent = "Approve";
  const no = document.createElement("button");
  no.type = "button"; no.className = "danger"; no.textContent = "Reject";
  ok.onclick = () => decideApproval(id, true, what, why, msg, [ok, no]);
  no.onclick = () => decideApproval(id, false, what, why, msg, [ok, no]);
  box.append(head, what, why, ok, no, msg);
  card.append(box);
  $("chat").append(card);
  $("chat").scrollTop = $("chat").scrollHeight;
}

async function decideApproval(id, approve, what, why, msg, buttons) {
  buttons.forEach(b => { b.disabled = true; });
  msg.textContent = "Sending…";
  try {
    const res = await jpost(`/api/approvals/${id}/decide`, {
      approve, note: why.value.trim(), instruction: what.value.trim()
    });
    msg.textContent = res.status === "approved" ? "Approved." : "Rejected.";
    what.disabled = true;
    why.disabled = true;
  } catch (e) {
    msg.textContent = e.message;
    buttons.forEach(b => { b.disabled = false; });
  }
}

function closeApproval(ev) {
  const card = approvalCard(ev.approval_id);
  if (!card) return;
  card.querySelectorAll("button, textarea, input").forEach(el => { el.disabled = true; });
  const status = card.querySelector("[role=status]");
  if (status && !status.textContent) {
    status.textContent = ev.status === "expired" ? "Expired — the agent was skipped." : (ev.text || "");
  }
}


// ---- team tests and version history ---------------------------------------

let testPoll = null;

function el(tag, text, cls) {
  const e = document.createElement(tag);
  if (text !== undefined) e.textContent = text;
  if (cls) e.className = cls;
  return e;
}

function renderCases(data) {
  const box = $("tst-list");
  box.textContent = "";
  const cases = (data && data.cases) || [];
  const last = ((data && data.runs) || [])[0];
  for (const c of cases) {
    const row = el("div", "", "row");
    row.style.cssText = "justify-content:space-between;gap:8px";
    const label = el("span", `${c.name} · ${c.criteria.length} check(s)` +
                             (c.attempts > 1 ? ` · ${c.attempts} tries` : ""));
    const del = el("button", "Remove", "danger");
    del.type = "button";
    del.onclick = () => deleteTestCase(c.id);
    row.append(label, del);
    box.append(row);
  }
  $("tst-status").textContent = cases.length
    ? `${cases.length} test(s)` + (last && last.summary && last.summary.cases
        ? ` · last run: ${last.summary.passed}/${last.summary.cases} passed` : "")
    : "No tests yet — save a run below, or add one";
  $("tst-run").disabled = !cases.length || !!(data && data.active);
}

function renderTestRun(run) {
  const box = $("tst-results");
  box.textContent = "";
  if (!run) return;
  const sm = run.summary || {};
  const running = run.status === "running" || run.status === "stopping";
  const done = (run.results || []).length;
  box.append(el("div", running
    ? `Running… ${done} test(s) started`
    : sm.error ? `The tests could not finish: ${sm.error}`
    : `${sm.passed}/${sm.cases} passed · $${(sm.cost || 0).toFixed(4)} · ${Math.round(sm.seconds || 0)}s` +
      (run.status === "stopped" ? " · stopped early" : ""), "label"));
  if (sm.regressions && sm.regressions.length) {
    box.append(el("div", "Got worse: " + sm.regressions.join(", "), "label"));
  }
  if (sm.fixed && sm.fixed.length) {
    box.append(el("div", "Got better: " + sm.fixed.join(", "), "label"));
  }
  for (const r of run.results || []) {
    const head = el("div", `${r.passed ? "Passed" : "Failed"} · ${r.name} · ` +
                            `${r.passes}/${r.attempts.length} tries ok (needs ${r.needed})`);
    box.append(head);
    if (!r.passed) {
      const bad = new Set();
      for (const a of r.attempts) {
        if (a.error) bad.add(a.error);
        for (const c of a.criteria) if (!c.ok) bad.add(`${c.criterion} — ${c.detail}`);
      }
      for (const b of bad) box.append(el("div", "  ✗ " + b, "label"));
    }
  }
}

async function loadTests() {
  if (!activeTeam) { renderCases(null); renderTestRun(null); return; }
  try {
    const data = await (await api(`/api/teams/${activeTeam}/tests`)).json();
    renderCases(data);
    const show = data.active || (data.runs[0] && data.runs[0].id);
    if (show) {
      const run = await (await api(`/api/teams/${activeTeam}/tests/runs/${show}`)).json();
      renderTestRun(run);
      if (data.active) pollTestRun(data.active);
    } else {
      renderTestRun(null);
    }
  } catch {
    renderCases(null);
  }
  loadVersions();
  loadTestSchedule();
}

function openTestsPop() {
  if (!activeTeam) return;
  loadTests();
  togglePop($("tests-pop"), $("btn-tests"));
}

function parseCriteria(text) {
  return text.split("\n").map(l => l.trim()).filter(Boolean);
}

async function addTestCase() {
  if (!activeTeam) return;
  const btn = $("tst-add");
  btn.disabled = true;
  $("tst-note").textContent = "Saving…";
  try {
    await jpost(`/api/teams/${activeTeam}/tests/cases`, {
      name: $("tst-name").value.trim(),
      message: $("tst-message").value.trim(),
      criteria: parseCriteria($("tst-criteria").value),
      attempts: parseInt($("tst-attempts").value, 10) || 1
    });
    $("tst-name").value = $("tst-message").value = $("tst-criteria").value = "";
    $("tst-note").textContent = "Test added.";
    loadTests();
  } catch (e) {
    $("tst-note").textContent = e.message;
  } finally {
    btn.disabled = false;
  }
}

async function saveRunAsTest() {
  if (!activeTeam) return;
  if (typeof lastRunId === "undefined" || !lastRunId) {
    $("tst-note").textContent = "Run the team once first, then save that run as a test.";
    return;
  }
  $("tst-note").textContent = "Saving…";
  try {
    const res = await jpost(`/api/teams/${activeTeam}/tests/cases/from-run`, {
      run_id: lastRunId,
      criteria: parseCriteria($("tst-criteria").value),
      attempts: parseInt($("tst-attempts").value, 10) || 1
    });
    $("tst-note").textContent = res.default_criteria
      ? "Saved with a general check. Add specific checks by removing it and adding the test yourself."
      : "Saved.";
    loadTests();
  } catch (e) {
    $("tst-note").textContent = e.message;
  }
}

async function deleteTestCase(id) {
  if (!activeTeam) return;
  try {
    await api(`/api/teams/${activeTeam}/tests/cases/${id}`, { method: "DELETE" });
    loadTests();
  } catch (e) {
    $("tst-note").textContent = e.message;
  }
}

async function runTests() {
  if (!activeTeam) return;
  const btn = $("tst-run");
  btn.disabled = true;
  $("tst-note").textContent = "Starting…";
  try {
    const res = await jpost(`/api/teams/${activeTeam}/tests/run`, {});
    $("tst-note").textContent = `Running ${res.runs} run(s)…`;
    pollTestRun(res.test_run_id);
  } catch (e) {
    $("tst-note").textContent = e.message;
    btn.disabled = false;
  }
}

function pollTestRun(id) {
  clearInterval(testPoll);
  $("tst-stop").hidden = false;
  $("tst-stop").dataset.id = id;
  const tick = async () => {
    try {
      const run = await (await api(`/api/teams/${activeTeam}/tests/runs/${id}`)).json();
      renderTestRun(run);
      if (run.status !== "running" && run.status !== "stopping") {
        clearInterval(testPoll);
        $("tst-stop").hidden = true;
        $("tst-run").disabled = false;
        $("tst-note").textContent = "";
        loadVersions();
      }
    } catch {
      clearInterval(testPoll);
    }
  };
  testPoll = setInterval(tick, 2000);
  tick();
}

async function stopTests() {
  const id = $("tst-stop").dataset.id;
  if (!activeTeam || !id) return;
  try {
    await jpost(`/api/teams/${activeTeam}/tests/runs/${id}/stop`, {});
    $("tst-note").textContent = "Stopping after the current run…";
  } catch (e) {
    $("tst-note").textContent = e.message;
  }
}

async function loadVersions() {
  const box = $("ver-list");
  box.textContent = "";
  if (!activeTeam) return;
  try {
    const data = await (await api(`/api/teams/${activeTeam}/versions`)).json();
    for (const v of data.versions || []) {
      const row = el("div", "", "row");
      row.style.cssText = "justify-content:space-between;gap:8px";
      const when = new Date(v.created * 1000).toLocaleString();
      row.append(el("span", `v${v.version}${v.version === data.current ? " (current)" : ""} · ${when}` +
                            (v.note ? ` · ${v.note}` : "")));
      if (v.version !== data.current) {
        const b = el("button", "Restore", "row");
        b.type = "button";
        b.onclick = () => restoreVersion(v.version);
        row.append(b);
      }
      box.append(row);
    }
    if (!(data.versions || []).length) box.append(el("span", "No earlier versions yet", "label"));
  } catch { /* history is a convenience; testing still works */ }
}

async function restoreVersion(n) {
  if (!activeTeam) return;
  $("tst-note").textContent = `Restoring v${n}…`;
  try {
    await jpost(`/api/teams/${activeTeam}/versions/${n}/restore`, {});
    $("tst-note").textContent = `Restored v${n}. The previous setup is kept in the list.`;
    loadRunCrew();
    loadVersions();
  } catch (e) {
    $("tst-note").textContent = e.message;
  }
}


const DAY_NAMES = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

function fillTestSchedule(info) {
  const i = info || { enabled: false, hour: 7, minute: 0, days: [0,1,2,3,4,5,6],
                      notify: "failures", delivery_configured: false };
  $("tsch-on").checked = !!i.enabled;
  const pad = (n) => String(n).padStart(2, "0");
  $("tsch-time").value = `${pad(i.hour)}:${pad(i.minute)}`;
  $("tsch-notify").value = i.notify || "failures";
  const box = $("tsch-days");
  box.textContent = "";
  DAY_NAMES.forEach((name, d) => {
    const label = el("label", "", "ptt");
    const cb = document.createElement("input");
    cb.type = "checkbox";
    cb.value = String(d);
    cb.checked = (i.days || []).includes(d);
    label.append(cb, document.createTextNode(name));
    box.append(label);
  });
  $("tsch-note").textContent = i.delivery_configured || !i.enabled ? ""
    : "No delivery URL is set, so results stay in this list. Add one under Webhook to get a message.";
}

async function loadTestSchedule() {
  if (!activeTeam) { fillTestSchedule(null); return; }
  try {
    fillTestSchedule(await (await api(`/api/teams/${activeTeam}/tests/schedule`)).json());
  } catch {
    fillTestSchedule(null);
  }
}

async function saveTestSchedule() {
  if (!activeTeam) return;
  const btn = $("tsch-save");
  btn.disabled = true;
  $("tsch-note").textContent = "Saving…";
  try {
    const [h, m] = ($("tsch-time").value || "07:00").split(":").map(n => parseInt(n, 10));
    const res = await jpatch(`/api/teams/${activeTeam}/tests/schedule`, {
      enabled: $("tsch-on").checked,
      hour: h, minute: m,
      days: [...$("tsch-days").querySelectorAll("input:checked")].map(i => parseInt(i.value, 10)),
      notify: $("tsch-notify").value
    });
    fillTestSchedule(res);
    if (!$("tsch-note").textContent) {
      $("tsch-note").textContent = res.enabled ? "Saved. The tests will run on schedule." : "Saved. Scheduled tests are off.";
    }
  } catch (e) {
    $("tsch-note").textContent = e.message;
  } finally {
    btn.disabled = false;
  }
}

