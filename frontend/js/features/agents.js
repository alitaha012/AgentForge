function tierField(a) {
  if (!cheapTier.enabled) return "";
  if ((a.manages || []).length) return "";
  const cheap = (a.model_tier === "cheap");
  const small = esc(cheapTier.model || "the smaller model");
  return `
      <label>Model
        <select id="ed-tier">
          <option value="capable" ${cheap ? "" : "selected"}>Capable — reads sources and works things out</option>
          <option value="cheap" ${cheap ? "selected" : ""}>Lighter (${small}) — renders results others derived</option>
        </select>
      </label>
      <p class="hint">Lighter costs less on every turn. Give it only to an
      agent that assembles or formats work another agent already produced:
      asked to derive something from a source, a smaller model invents
      rather than fails, and the turn it costs to catch that is more than
      the tier saves.</p>`;
}


async function saveAgent(name, patch) {
  const r = await api(`/api/teams/${activeTeam}/agents/${encodeURIComponent(name)}`, {
    method: "PATCH", headers: { "Content-Type": "application/json" },
    body: JSON.stringify(patch),
  });
  const j = await r.json();
  if (runSpec) {
    const t = runSpec.main_agent.name === name
      ? runSpec.main_agent
      : (runSpec.sub_agents || []).find(a => a.name === name);
    if (t) Object.assign(t, j.agent);
  }
  return j;
}

function markPicked() {
  document.querySelectorAll(".fig-wrap").forEach(el =>
    el.classList.toggle("picked", el.dataset.agent === picked));
}

function wireEditor(a) {
  const nick = document.getElementById("ed-nick");
  const pers = document.getElementById("ed-pers");
  const mem = document.getElementById("ed-mem");
  const tier = document.getElementById("ed-tier");
  const role = document.getElementById("ed-role");
  const dept = document.getElementById("ed-dept");
  const prompt = document.getElementById("ed-prompt");
  const active = document.getElementById("ed-active");
  const clone = document.getElementById("ed-clone");
  const save = document.getElementById("ed-save");
  const note = document.getElementById("ed-note");
  if (!save) return;

  save.onclick = async () => {
    save.disabled = true; note.textContent = "Saving…";
    try {
      await saveAgent(a.name, {
        nickname: nick.value.trim(),
        personality: pers.value.trim(),
        memory_enabled: mem.checked,
        ...(tier ? { model_tier: tier.value } : {}),
        ...(role ? { role: role.value.trim() } : {}),
        ...(dept ? { department: dept.value.trim() } : {}),
        ...(prompt ? { system_prompt: prompt.value.trim() } : {}),
        ...(active ? { active: active.checked } : {}),
      });
      note.textContent = "Saved. Takes effect on the next run.";
      if (activeTeam) {
        const fresh = await (await api(`/api/teams/${activeTeam}`)).json();
        if (fresh.spec) runSpec = fresh.spec;
      }
      if (runSpec) renderCrew(runSpec, null);
      else if (spec) renderCrew(spec);
      markPicked();
    } catch (e) { note.textContent = e.message; }
    finally { save.disabled = false; }
  };

  if (clone) {
    clone.onclick = async () => {
      clone.disabled = true; note.textContent = "Copying…";
      try {
        const r = await api(
          `/api/teams/${activeTeam}/agents/${encodeURIComponent(a.name)}/clone`, {
            method: "POST", headers: { "Content-Type": "application/json" },
            body: JSON.stringify({}),
          });
        const out = await r.json();
        const fresh = await (await api(`/api/teams/${activeTeam}`)).json();
        runSpec = fresh.spec || runSpec;
        picked = out.cloned || picked;
        renderCrew(runSpec, null);
        markPicked();
        renderTrace();
        bubble("system", `Added ${out.cloned}, a copy of ${a.name}.`);
      } catch (e) { note.textContent = e.message || "Could not copy that agent."; }
      finally { clone.disabled = false; }
    };
  }

  const del = document.getElementById("ed-delete");
  const delNote = document.getElementById("ed-del-note");
  if (del) {
    let armed = false;
    del.onclick = async () => {


      if (!armed) {
        armed = true;
        del.textContent = `Really delete ${a.name}?`;
        delNote.textContent = "Press again to confirm. Click elsewhere to cancel.";
        setTimeout(() => {
          armed = false;
          del.textContent = "Delete this agent";
          delNote.textContent = "Removes it and its memory. Cannot be undone.";
        }, 5000);
        return;
      }
      del.disabled = true;
      delNote.textContent = "Deleting…";
      try {
        const r = await api(
          `/api/teams/${activeTeam}/agents/${encodeURIComponent(a.name)}`,
          { method: "DELETE" });
        const out = await r.json();


        bubble("system", `Deleted ${out.deleted}.`
          + (out.changes && out.changes.length
             ? " " + out.changes.join("; ") + "." : ""));
        picked = null;
        const fresh = await (await api(`/api/teams/${activeTeam}`)).json();
        runSpec = fresh.spec || runSpec;
        renderCrew(runSpec, null);
        renderTrace();
      } catch (e) {
        delNote.textContent = e.message || "Could not delete that agent.";
        del.disabled = false;
      }
    };
  }

  const memBox = document.getElementById("ed-memory");
  const memSave = document.getElementById("ed-memory-save");
  if (memBox && activeTeam) {
    api(`/api/teams/${activeTeam}/agents/${encodeURIComponent(a.name)}/memory`)
      .then(r => r.json())
      .then(m => { memBox.value = m.content || "(nothing remembered yet)"; })
      .catch(() => { memBox.value = "(could not read it)"; });
    memSave.onclick = async () => {
      memSave.disabled = true;
      try {
        await api(`/api/teams/${activeTeam}/agents/${encodeURIComponent(a.name)}/memory`, {
          method: "PUT", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ content: memBox.value }),
        });
        note.textContent = "Memory saved.";
      } catch (e) { note.textContent = e.message; }
      finally { memSave.disabled = false; }
    };
  }
}


let picked = null, runEvents = [], runStart = 0, runTimer = null, runBusy = false;

function agentByName(sp, name) {
  if (!sp) return null;
  if (sp.main_agent && sp.main_agent.name === name)
    return { ...sp.main_agent, role: "Runs the team", supervisor: true };
  return (sp.sub_agents || []).find(a => a.name === name) || null;
}

function briefHtml(a) {
  const row = (k, v) => v ? `<dt>${k}</dt><dd>${v}</dd>` : "";
  const grants = [...(a.toolsets || []), ...(a.skills || [])]
    .map(t => `<span class="tool">${esc(t)}</span>`).join("") ||
    `<span class="tag">none — it delegates</span>`;
  return `<div class="brief">
    <header>
      ${figure(a.name, { lead: !!a.supervisor || (a.manages || []).length > 0, size: 44 })}
      <div><h3>${esc(a.nickname || a.name)}</h3>
        <div class="who-role">${a.nickname ? esc(a.name) + " · " : ""}${esc(a.role || "")}</div></div>
      <button class="close" id="brief-close" title="Close">×</button>
    </header>
    <dl>
      ${row("Can use", grants)}
      ${row("Leads", (a.manages || []).map(esc).join(", "))}
      ${row("Thinks", a.reasoning ? esc(a.reasoning) : "")}
      ${row("Model", a.model_tier === "cheap" ? "cheap tier" : "capable")}
      ${row("Expects", (a.inputs || []).map(esc).join(", "))}
      ${row("Produces", (a.outputs || []).map(esc).join(", "))}
    </dl>
    ${a.system_prompt ? `<div class="say">${esc(a.system_prompt)}</div>` : ""}
    ${activeTeam ? `
    <div class="edit">
      <label>Call it
        <input id="ed-nick" value="${esc(a.nickname || "")}" placeholder="${esc(a.name)}" />
      </label>
      <label>Manner
        <textarea id="ed-pers" placeholder="How it should come across — brisk, careful, plain-spoken. Not what it does.">${esc(a.personality || "")}</textarea>
      </label>
      ${a.supervisor ? "" : `<label>Department
        <input id="ed-dept" value="${esc(a.department || "")}" maxlength="40" placeholder="General" />
      </label>`}
      ${a.supervisor ? "" : `<label>Job title
        <input id="ed-role" value="${esc(a.role || "")}" maxlength="200" />
      </label>`}
      <label>Instructions
        <textarea id="ed-prompt" class="memview" spellcheck="false">${esc(a.system_prompt || "")}</textarea>
      </label>
      ${tierField(a)}
      ${a.supervisor ? "" : `<label class="check">
        <input type="checkbox" id="ed-active" ${a.active === false ? "" : "checked"} />
        Takes work (switch off to pause it)
      </label>`}
      <label class="check">
        <input type="checkbox" id="ed-mem" ${a.memory_enabled === false ? "" : "checked"} />
        Keeps its own memory between runs
      </label>
      <label>What it remembers
        <textarea class="memview" id="ed-memory" spellcheck="false"></textarea>
      </label>
      <div class="row">
        <button class="ghost" id="ed-memory-save">Save memory</button>
        <span class="grow" id="ed-note"></span>
        <button class="primary" id="ed-save">Save agent</button>
      </div>
      ${a.supervisor ? "" : `<div class="row">
        <button class="ghost" id="ed-clone">Copy this agent</button>
        <span class="grow">Adds a copy with the same role, tools and model.</span>
      </div>`}
      <div class="row danger-row">
        <button class="danger" id="ed-delete">Delete this agent</button>
        <span class="grow" id="ed-del-note">Removes it and its memory. Cannot be undone.</span>
      </div>
    </div>` : ""}
  </div>`;
}

let briefOpener = null;

function pickAgent(name) {
  const opening = picked !== name;


  if (opening) {
    briefOpener = document.querySelector(
      `.fig-wrap[data-agent="${CSS.escape(name)}"]`);
  }
  picked = opening ? name : null;
  document.querySelectorAll(".fig-wrap").forEach(el =>
    el.classList.toggle("picked", el.dataset.agent === picked));
  if (mode === "run") renderTrace();
  else renderSpec();

  const panel = document.querySelector(".brief");
  if (picked && panel) {
    trapFocus(panel);
    (panel.querySelector("button, input, textarea") || panel).focus();
  } else if (!picked && briefOpener) {
    briefOpener.focus(); briefOpener = null;
  }
}


function trapFocus(panel) {
  panel.addEventListener("keydown", (e) => {
    if (e.key !== "Tab") return;
    const stops = [...panel.querySelectorAll(
      'button, [href], input, select, textarea, [tabindex]:not([tabindex="-1"])')]
      .filter(el => !el.disabled && el.offsetParent !== null);
    if (!stops.length) return;
    const first = stops[0], last = stops[stops.length - 1];
    if (e.shiftKey && document.activeElement === first) {
      e.preventDefault(); last.focus();
    } else if (!e.shiftKey && document.activeElement === last) {
      e.preventDefault(); first.focus();
    }
  });
}

function wireCrew() {
  const crew = $("crew");


  crew.onmouseover = (e) => {
    if (e.target.closest(".fig-wrap")) crew.classList.add("focused");
  };
  crew.onmouseout = (e) => {
    if (!e.relatedTarget || !crew.contains(e.relatedTarget))
      crew.classList.remove("focused");
  };
  document.querySelectorAll(".fig-wrap").forEach(el => {
    el.tabIndex = 0;
    el.onclick = () => pickAgent(el.dataset.agent);
    el.onkeydown = (e) => {
      if (e.key === "Enter" || e.key === " ") { e.preventDefault(); pickAgent(el.dataset.agent); }
    };
  });
}

function wireBrief() {
  const sp = runSpec || spec;
  const a = picked && agentByName(sp, picked);
  if (a) wireEditor(a);
  const c = document.getElementById("brief-close");
  if (c) c.onclick = () => pickAgent(picked);
  const f = document.getElementById("clear-filter");
  if (f) f.onclick = () => pickAgent(picked);
}
