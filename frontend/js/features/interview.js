/* ---------------------------------------------------------- the architect */
function stage(state, line, hint) {
  $("stage-fig").innerHTML = figure("architect", { lead: true, size: 52, state });
  if (line !== undefined) $("stage-line").textContent = line;
  $("stage-hint").innerHTML = hint || "";
}

function stageProgress() {
  const f = (progress && progress.filled) || {};
  const missing = (progress && progress.missing) || SLOTS;
  $("stage-meter").innerHTML = SLOTS.map(s => {
    const done = Object.prototype.hasOwnProperty.call(f, s) && !missing.includes(s);
    return `<i class="${done ? "on" : ""}" title="${s}"></i>`;
  }).join("");
}

/* ---------------------------------------------------------------- build mode */
/* A session id, opening one if the page does not have it.

   newSession() clears the conversation, which is right when the user asks
   to start over and wrong when we are halfway through sending a message.
   This only fetches an id. */
async function ensureSession() {
  if (sessionId) return sessionId;
  const r = await jpost("/api/session", {});
  sessionId = r.session_id;
  return sessionId;
}

async function newSession() {
  const r = await jpost("/api/session", {});
  sessionId = r.session_id; spec = null; issues = []; progress = null; built = null;
  resetFilesNote(); loadFiles();   // a new session starts with an empty tray
  justFilled = []; picked = null; runEvents = [];
  renderCrew(null);
  stage("idle", "Tell me what you want done.",
        "I'll ask until the job is clear, then show you the team.");
  stageProgress();
  $("chat").innerHTML = "";
  $("right").innerHTML = `<div class="empty">Describe the work on the left. The team takes shape here as the picture gets clearer.</div>`;
  $("btn-create").disabled = true;
  $("buildnote").textContent = "Nothing drafted yet.";
  bubble("architect", "Tell me what you want done, in your own words. I'll ask until the job is clear, show you the team I'd build, and only create it once you say so.");
}

async function sendBuild(text) {
  bubble("you", text, "me");
  const ph = bubble("architect", "…");
  stage("thinking", "Thinking that through…", "");
  try {
    await ensureSession();
    let r;
    try {
      r = await jpost("/api/chat", { session_id: sessionId, message: text });
    } catch (e) {
      // The server does not know this session: it restarted, or the
      // database was replaced under us. Open a fresh one and send again
      // rather than leaving the person with a dead composer. Say so,
      // because the architect has lost the thread and they need to know
      // why it is suddenly asking from the start.
      if (e.status !== 404 && e.status !== 422) throw e;
      sessionId = null;
      await ensureSession();
      bubble("system", "The server had lost this conversation, so I started a "
                     + "fresh one. You may need to repeat the last thing you said.");
      r = await jpost("/api/chat", { session_id: sessionId, message: text });
    }
    ph.textContent = r.reply || "(no reply)";
    liveSpeak(r.reply || "");
    if (r.took_ms) {
      const s = (r.took_ms / 1000).toFixed(1);
      const n = document.createElement("div");
      n.className = "took" + (r.took_ms > 15000 ? " slow" : "");
      n.textContent = `${s}s`;
      ph.appendChild(n);
    }
    issues = r.issues || [];
    const before = new Set(Object.keys((progress && progress.filled) || {}));
    progress = r.progress || progress;
    justFilled = Object.keys((progress && progress.filled) || {})
                       .filter(k => !before.has(k));
    if (r.spec) { spec = r.spec; renderSpec(); renderCrew(spec); }
    else renderInterview();
    speakLastReply(r);
    $("btn-create").disabled = !r.ready;
    $("buildnote").textContent = r.spec
      ? (r.ready ? "Team ready. Review it, then activate." : "Team drafted but has blocking problems.")
      : "Still gathering requirements.";
  } catch (e) {
    ph.textContent = e.message;
    stage("idle", "That didn't go through.", "The reason is in the message on the left.");
  }
}

function speakLastReply(r) {
  const missing = (progress && progress.missing) || [];
  if (r.spec) {
    stage("idle", "Here's the team I'd build.",
          "Look it over on the right. <b>Create team</b> when you're happy.");
  } else if (progress && progress.ready) {
    stage("talking", "I have everything I need.",
          "Say <b>confirm</b> and I'll draw up the team.");
  } else if (missing.length) {
    stage("talking", `Next: ${missing[0]}.`,
          `${SLOTS.length - missing.length} of ${SLOTS.length} answered · still to cover <b>${missing.join(", ")}</b>`);
  } else {
    stage("talking");
  }
  stageProgress();
}

function slotsHtml() {
  if (!progress) return "";
  const f = progress.filled || {}, missing = progress.missing || [];
  const rows = SLOTS.map(s => {
    const done = Object.prototype.hasOwnProperty.call(f, s) && !missing.includes(s);
    const fresh = justFilled.includes(s) ? " just-filled" : "";
    return `<div class="slot ${done ? "done" : "todo"}${fresh}" data-slot="${s}"
                 ${done ? 'title="Click to read the whole answer"' : ""}>
      <span class="mark">${done ? "✓" : "○"}</span>
      <span class="nm">${s}</span>
      <span class="val">${done ? esc(f[s]) : "—"}</span></div>`;
  }).join("");
  const n = SLOTS.filter(s => Object.prototype.hasOwnProperty.call(f, s)
                              && !(progress.missing||[]).includes(s)).length;
  return `<div class="slots"><h3>Answered ${n} of ${SLOTS.length}</h3>${rows}</div>`;
}

/* The same checklist, once a team exists.

   A finished team with "Answered 2 of 7" underneath it reads as a
   contradiction — the panel looks like it is still gathering while the
   build button is live. Either the questions were all answered, in which
   case the list has done its job and goes away, or the architect designed
   from less than it had, which is worth saying plainly once rather than
   leaving the user to count checkmarks. */
function slotsAfterSpec() {
  if (!progress) return "";
  const f = progress.filled || {}, missing = progress.missing || [];
  const open = SLOTS.filter(s => !Object.prototype.hasOwnProperty.call(f, s)
                                 || missing.includes(s));
  if (!open.length) return "";
  return `<div class="issue warning">Designed from ${SLOTS.length - open.length}
    of ${SLOTS.length} answered — nothing was recorded for
    ${open.map(esc).join(", ")}. Read the agents below before you create the
    team, and say so in the chat if something is wrong.</div>`;
}

function wireSlots() {
  document.querySelectorAll(".slot.done").forEach(el =>
    el.addEventListener("click", () => el.classList.toggle("open")));
}

function renderInterview() {
  const iss = issues.map(i => `<div class="issue ${i.level}">${esc(i.message)}</div>`).join("");
  const s = slotsHtml();
  $("right-title").textContent = "What the job needs";
  $("right-tag").textContent = progress && progress.ready ? "ready to build" : "gathering";
  $("right").innerHTML = iss + s ||
    `<div class="empty">Describe the work on the left. The team takes shape here as the picture gets clearer.</div>`;
  wireSlots();
  if (progress) {
    const n = (progress.missing || []).length;
    $("buildnote").textContent = progress.ready
      ? "Everything answered. Confirm the plan on the left."
      : `Still to answer: ${(progress.missing || []).join(", ") || "—"}`;
  }
}

function renderSpec() {
  $("right-title").textContent = spec.team_name;
  $("right-tag").textContent = `${spec.sub_agents.length} sub-agents`;
  const iss = issues.map(i => `<div class="issue ${i.level}">${esc(i.message)}</div>`).join("");
  const builtBox = built ? `<div class="built">${esc(built.team_dir)}\n` +
    (built.files || []).map(f => "  " + esc(f)).join("\n") + `</div>` : "";
  const sup = `
    <div class="card sup">
      <h3>${esc(spec.main_agent.name)} <span class="tag">main</span></h3>
      <div class="role">${esc(spec.main_agent.goal)}</div>
      <details class="prompt"><summary>system prompt</summary>
        <textarea data-path="main_agent.system_prompt">${esc(spec.main_agent.system_prompt)}</textarea>
      </details>
    </div>`;
  const subs = spec.sub_agents.map((a, i) => `
    <div class="card">
      <h3>${esc(a.name)}</h3>
      <div class="role">${esc(a.role)}</div>
      <div>${(a.toolsets||[]).map(t => `<span class="tool">${esc(t)}</span>`).join("")
            || '<span class="tag">no toolsets</span>'}${
            (a.skills||[]).map(s => `<span class="tool" style="background:#2a2440;border-color:#413a60;color:#c9bbe8">${esc(s)}</span>`).join("")}${
            a.reasoning ? `<span class="tag" style="margin-left:4px">${esc(a.reasoning)}</span>` : ""}</div>
      <details class="prompt"><summary>system prompt</summary>
        <textarea data-path="sub_agents.${i}.system_prompt">${esc(a.system_prompt)}</textarea>
      </details>
    </div>`).join("");
  const rules = spec.handoff_rules.length ? `
    <div class="card"><h3>handoffs</h3>${spec.handoff_rules.map(r =>
      `<div class="role">${esc(r.from)} → ${esc(r.to)} — ${esc(r.when)}</div>`).join("")}</div>` : "";
  const gaps = (spec.unsupported_requests || []).length ? `
    <div class="issue warning">Not covered by available tools: ${spec.unsupported_requests.map(esc).join("; ")}</div>` : "";
  const openBrief = picked ? briefHtml(agentByName(spec, picked) || {}) : "";
  $("right").innerHTML = openBrief + builtBox + iss + gaps + slotsAfterSpec()
                       + sup + subs + rules;
  wireSlots(); wireBrief();

  $("right").querySelectorAll("textarea[data-path]").forEach(ta => {
    ta.addEventListener("input", () => {
      const p = ta.dataset.path.split(".");
      if (p[0] === "main_agent") spec.main_agent.system_prompt = ta.value;
      else spec.sub_agents[+p[1]].system_prompt = ta.value;
    });
  });
}

async function createTeam() {
  $("btn-create").disabled = true;
  $("buildnote").textContent = "Creating agents…";
  try {
    const r = await jpost(`/api/spec/${sessionId}/confirm`, { spec });
    if (!r.created) {
      issues = r.issues || []; renderSpec();
      $("buildnote").textContent = "Blocked — fix the errors above.";
      $("btn-create").disabled = false; return;
    }
    activeTeam = r.team_id;
    built = r.built || null;
    renderSpec();
    renderCrew(spec);
    stage("idle", `${spec.sub_agents.length + 1} agents are ready.`,
          "Switch to <b>Run</b> and give them something to do.");
    $("buildnote").textContent = built
      ? `${spec.sub_agents.length + 1} agents written to ${built.team_dir}`
      : `Created on ${r.runtime}.`;
    await loadStatus();
    setMode("run");
    bubble("system", `Team "${spec.team_name}" is live. Talk to it below.`);
  } catch (e) {
    $("buildnote").textContent = "Create failed: " + e.message;
    $("btn-create").disabled = false;
  }
}
