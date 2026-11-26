// Team memory: short notes a team keeps between runs. The owner can add,
// fix and remove them; the team adds its own when a run teaches it something
// lasting. Everything is shown as text, never as markup.

let memoryData = { enabled: true, notes: [], max_notes: 40, max_len: 300 };
let memoryArmed = false;

// Which notes the pane is showing: this team's, the person's own, or the
// team's project's. Each has its own endpoint; everything else is shared.
let memScope = "team";
let memProject = "";

function memBase() {
  if (memScope === "user") return "/api/memory/user";
  if (memScope === "project")
    return memProject ? `/api/projects/${encodeURIComponent(memProject)}/memory` : "";
  return activeTeam ? `/api/teams/${activeTeam}/memory` : "";
}

const MEM_BLURB = {
  team: "Notes this team keeps between runs. Its supervisor reads them at the start of every run.",
  user: "Notes about you. Every team you run reads them, so say it once.",
  project: "Notes shared by every team in this project.",
};
const MEM_EMPTY = {
  team: "Open a team to see what it remembers.",
  user: "Nothing remembered about you yet.",
  project: "Put this team in a project to give its teams shared notes.",
};

function memSend(method, path, body) {
  return api(path, {
    method, headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body || {}),
  }).then(r => r.json());
}

function memoryNote(text) { $("mem-note").textContent = text || ""; }

function renderMemory(data) {
  if (data) memoryData = data;
  const box = $("mem-list");
  box.textContent = "";
  const none = !memBase();
  const blurb = $("mem-blurb");
  if (blurb) blurb.textContent = MEM_BLURB[memScope];
  document.querySelectorAll("#mem-scopes button").forEach(b =>
    b.setAttribute("aria-pressed", String(b.dataset.scope === memScope)));
  const prow = $("mem-project-row");
  if (prow) prow.hidden = memScope !== "project";
  $("mem-on").disabled = none || memScope === "project";
  $("mem-on").parentElement.hidden = memScope === "project";
  const lead = $("mem-on").nextSibling;
  if (lead) lead.textContent = memScope === "user"
    ? " Let my teams remember things about me" : " Let this team remember things";
  $("mem-new").disabled = none;
  $("mem-add").disabled = none;
  $("mem-clear").hidden = none || !memoryData.notes.length;
  $("mem-on").checked = !!memoryData.enabled;
  if (none) {
    box.append(el("div", MEM_EMPTY[memScope], "label"));
    return;
  }
  if (!memoryData.notes.length) {
    box.append(el("div", memScope === "team"
      ? "Nothing remembered yet. Add a note, or the team will keep lasting things you tell it."
      : "Nothing remembered yet. Add a note, or the team will keep lasting things you tell it.", "label"));
  }
  memoryData.notes.forEach(n => {
    const row = el("div", "", "mem-note");
    row.dataset.id = n.id;
    row.append(el("span", n.text, "mem-text"));
    row.append(el("span", n.source === "agent" ? "team" : "you", "mem-src"));
    const edit = el("button", "Edit", "ghost");
    edit.type = "button";
    edit.onclick = () => editMemoryRow(row, n);
    const del = el("button", "Remove", "danger");
    del.type = "button";
    del.onclick = () => removeMemory(n.id);
    row.append(edit, del);
    box.append(row);
  });
  $("mem-count").textContent = `${memoryData.notes.length} of ${memoryData.max_notes} notes`;
}

function editMemoryRow(row, n) {
  row.textContent = "";
  const input = document.createElement("input");
  input.type = "text";
  input.value = n.text;
  input.maxLength = memoryData.max_len;
  input.setAttribute("aria-label", "Edit note");
  const save = el("button", "Save", "row");
  save.type = "button";
  const cancel = el("button", "Cancel", "ghost");
  cancel.type = "button";
  save.onclick = async () => {
    try {
      const res = await memSend("PATCH", `${memBase()}/${n.id}`, { text: input.value });
      if (!res.note) { memoryNote(res.detail || "Could not save that note."); return; }
      memoryNote("");
      await loadMemory();
    } catch (e) { memoryNote(e.message); }
  };
  cancel.onclick = () => renderMemory();
  input.onkeydown = e => { if (e.key === "Enter") save.onclick(); if (e.key === "Escape") cancel.onclick(); };
  row.append(input, save, cancel);
  input.focus();
}

async function loadMemory() {
  if (activeTeam && memScope !== "user") {
    try {
      const t = await (await api(`/api/teams/${activeTeam}`)).json();
      memProject = t.project || "";
      const pin = $("mem-project");
      if (pin) pin.value = memProject;
    } catch (e) { /* keep the last known project */ }
  }
  if (!memBase()) { renderMemory({ enabled: true, notes: [], max_notes: 40, max_len: 300 }); return; }
  try {
    renderMemory(await (await api(memBase())).json());
  } catch (e) {
    renderMemory({ enabled: true, notes: [], max_notes: 40, max_len: 300 });
    memoryNote(e.message);
  }
}

async function addMemory() {
  const input = $("mem-new");
  const text = input.value.trim();
  if (!text || !memBase()) return;
  $("mem-add").disabled = true;
  try {
    const res = await memSend("POST", memBase(), { text });
    if (res.note) { input.value = ""; memoryNote(""); }
    else memoryNote(res.detail || "Write something new to remember.");
    await loadMemory();
  } catch (e) {
    memoryNote(e.message);
  } finally {
    $("mem-add").disabled = !memBase();
  }
}

async function removeMemory(id) {
  try {
    await memSend("DELETE", `${memBase()}/${id}`);
    memoryNote("");
    await loadMemory();
  } catch (e) { memoryNote(e.message); }
}

// Clearing everything takes two clicks, so a stray one does nothing.
async function clearMemory() {
  const btn = $("mem-clear");
  if (!memoryArmed) {
    memoryArmed = true;
    btn.textContent = "Click again to remove every note";
    setTimeout(() => { memoryArmed = false; btn.textContent = "Clear all notes"; }, 4000);
    return;
  }
  memoryArmed = false;
  btn.textContent = "Clear all notes";
  try {
    await memSend("DELETE", memBase());
    memoryNote("");
    await loadMemory();
  } catch (e) { memoryNote(e.message); }
}

async function setMemoryOn(on) {
  try {
    await memSend("PUT", `${memBase()}/settings`, { enabled: !!on });
    memoryNote(on ? "" : (memScope === "user"
      ? "Your teams will not read or add notes about you until you switch this back on."
      : "This team will not read or add notes until you switch memory back on."));
  } catch (e) {
    memoryNote(e.message);
  }
  await loadMemory();
}

function setMemScope(scope) {
  memScope = scope;
  memoryNote("");
  loadMemory();
}

// Put the open team in a project (or out of one with an empty name).
async function saveMemProject() {
  if (!activeTeam) return;
  const name = ($("mem-project").value || "").trim();
  try {
    const res = await memSend("PUT", `/api/teams/${activeTeam}/project`, { project: name });
    memProject = res.project || "";
    memoryNote(memProject ? `This team is in project "${memProject}".` : "This team is not in a project.");
    await loadMemory();
  } catch (e) { memoryNote(e.message); }
}

function wireMemoryScopes() {
  document.querySelectorAll("#mem-scopes button").forEach(b => {
    b.onclick = () => setMemScope(b.dataset.scope);
  });
  const set = $("mem-project-set");
  if (set) set.onclick = saveMemProject;
}

function openMemoryPop() {
  memoryNote("");
  loadMemory();
  togglePop($("memory-pop"), $("btn-memory"));
}

if (typeof document !== "undefined") {
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", wireMemoryScopes);
  else wireMemoryScopes();
}
