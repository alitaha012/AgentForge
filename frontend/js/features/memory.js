// Team memory: short notes a team keeps between runs. The owner can add,
// fix and remove them; the team adds its own when a run teaches it something
// lasting. Everything is shown as text, never as markup.

let memoryData = { enabled: true, notes: [], max_notes: 40, max_len: 300 };
let memoryArmed = false;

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
  const none = !activeTeam;
  $("mem-on").disabled = none;
  $("mem-new").disabled = none;
  $("mem-add").disabled = none;
  $("mem-clear").hidden = none || !memoryData.notes.length;
  $("mem-on").checked = !!memoryData.enabled;
  if (none) {
    box.append(el("div", "Open a team to see what it remembers.", "label"));
    return;
  }
  if (!memoryData.notes.length) {
    box.append(el("div", "Nothing remembered yet. Add a note, or the team will keep "
      + "lasting things you tell it.", "label"));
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
      const res = await memSend("PATCH", `/api/teams/${activeTeam}/memory/${n.id}`, { text: input.value });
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
  if (!activeTeam) { renderMemory({ enabled: true, notes: [], max_notes: 40, max_len: 300 }); return; }
  try {
    renderMemory(await (await api(`/api/teams/${activeTeam}/memory`)).json());
  } catch (e) {
    renderMemory({ enabled: true, notes: [], max_notes: 40, max_len: 300 });
    memoryNote(e.message);
  }
}

async function addMemory() {
  const input = $("mem-new");
  const text = input.value.trim();
  if (!text || !activeTeam) return;
  $("mem-add").disabled = true;
  try {
    const res = await memSend("POST", `/api/teams/${activeTeam}/memory`, { text });
    if (res.note) { input.value = ""; memoryNote(""); }
    else memoryNote(res.detail || "Write something new to remember.");
    await loadMemory();
  } catch (e) {
    memoryNote(e.message);
  } finally {
    $("mem-add").disabled = !activeTeam;
  }
}

async function removeMemory(id) {
  try {
    await memSend("DELETE", `/api/teams/${activeTeam}/memory/${id}`);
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
    await memSend("DELETE", `/api/teams/${activeTeam}/memory`);
    memoryNote("");
    await loadMemory();
  } catch (e) { memoryNote(e.message); }
}

async function setMemoryOn(on) {
  try {
    await memSend("PUT", `/api/teams/${activeTeam}/memory/settings`, { enabled: !!on });
    memoryNote(on ? "" : "This team will not read or add notes until you switch memory back on.");
  } catch (e) {
    memoryNote(e.message);
  }
  await loadMemory();
}

function openMemoryPop() {
  memoryNote("");
  loadMemory();
  togglePop($("memory-pop"), $("btn-memory"));
}
