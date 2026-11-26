// Team knowledge base: the documents a team's agents can search, how to add
// them (files, pasted text, a web page), which agents may search them, and a
// way to try a search. Everything a document contains is shown as text.

let kbData = { docs: [], totals: { docs: 0, chunks: 0 }, limits: {}, types: [], agents: {} };

function kbNote(text) { $("kb-note").textContent = text || ""; }

function kbSend(method, path, body) {
  return api(path, {
    method, headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body || {}),
  }).then(r => r.json());
}

function kbSize(bytes) {
  const n = Number(bytes) || 0;
  return n >= 1048576 ? `${(n / 1048576).toFixed(1)} MB` : n >= 1024 ? `${Math.round(n / 1024)} KB` : `${n} B`;
}

function renderKnowledge(data) {
  if (data) kbData = data;
  const none = !activeTeam;
  ["kb-file", "kb-title", "kb-text", "kb-add-text", "kb-url", "kb-add-url", "kb-q", "kb-search"]
    .forEach(id => { $(id).disabled = none; });
  if (kbData.types && kbData.types.length) $("kb-file").accept = kbData.types.join(",");

  const box = $("kb-list");
  box.textContent = "";
  if (none) {
    box.append(el("div", "Open a team to give it documents.", "label"));
  } else if (!kbData.docs.length) {
    box.append(el("div", "No documents yet. Add a handbook, a policy or a web page below.", "label"));
  }
  kbData.docs.forEach(d => {
    const row = el("div", "", "kb-doc");
    row.dataset.id = d.id;
    const main = el("div", "", "kb-main");
    main.append(el("span", d.title, "kb-title"));
    main.append(el("span", `${d.kind} · ${d.chunks} passage${d.chunks === 1 ? "" : "s"} · ${kbSize(d.bytes)}`, "kb-meta"));
    if (d.warnings && d.warnings.length) {
      const w = el("span", `${d.warnings.length} line${d.warnings.length === 1 ? "" : "s"} read like instructions to an AI`, "kb-warn");
      w.title = d.warnings.map(x => `line ${x.line}: ${x.why}`).join("\n");
      main.append(w);
    }
    const del = el("button", "Remove", "danger");
    del.type = "button";
    del.onclick = () => removeKnowledgeDoc(d.id, del);
    row.append(main, del);
    box.append(row);
  });
  const t = kbData.totals || { docs: 0, chunks: 0 };
  const lim = kbData.limits || {};
  $("kb-count").textContent = none ? "" : `${t.docs} of ${lim.docs || "…"} documents · ${t.chunks} passages`
    + (kbData.fulltext === false ? " · basic search (this SQLite has no full-text index)" : "");

  const agents = $("kb-agents");
  agents.textContent = "";
  const names = Object.keys(kbData.agents || {});
  if (none || !names.length) {
    agents.append(el("div", "Open a team to choose which agents can search.", "label"));
  } else {
    if (kbData.docs.length && !names.some(n => kbData.agents[n])) {
      agents.append(el("div", "No agent can search these documents yet. Tick one below.", "label kb-hint"));
    }
    names.forEach(n => {
      const label = el("label", "", "ptt");
      const cb = document.createElement("input");
      cb.type = "checkbox";
      cb.value = n;
      cb.checked = !!kbData.agents[n];
      label.append(cb, document.createTextNode(n));
      agents.append(label);
    });
    const save = el("button", "Save who can search", "row");
    save.id = "kb-grants-save";
    save.type = "button";
    save.onclick = saveKnowledgeAgents;
    agents.append(save);
  }
}

async function loadKnowledge() {
  if (!activeTeam) { renderKnowledge({ docs: [], totals: { docs: 0, chunks: 0 }, limits: {}, types: [], agents: {} }); return; }
  try {
    renderKnowledge(await (await api(`/api/teams/${activeTeam}/knowledge`)).json());
  } catch (e) {
    renderKnowledge({ docs: [], totals: { docs: 0, chunks: 0 }, limits: {}, types: [], agents: {} });
    kbNote(e.message);
  }
}

function kbBusy(on, text) {
  ["kb-add-text", "kb-add-url", "kb-file"].forEach(id => { if ($(id)) $(id).disabled = on || !activeTeam; });
  if (text !== undefined) kbNote(text);
}

async function uploadKnowledge() {
  const input = $("kb-file");
  const list = [...(input.files || [])];
  if (!list.length || !activeTeam) return;
  const body = new FormData();
  list.forEach(f => body.append("files", f));
  kbBusy(true, list.length === 1 ? `Reading ${list[0].name}…` : `Reading ${list.length} files…`);
  try {
    const out = await (await api(`/api/teams/${activeTeam}/knowledge/upload`, { method: "POST", body })).json();
    const bad = (out.results || []).filter(r => !r.ok);
    const good = (out.results || []).length - bad.length;
    kbNote([good ? `Added ${good} document${good === 1 ? "" : "s"}.` : "",
            ...bad.map(r => `${r.title}: ${r.error}`)].filter(Boolean).join(" "));
    input.value = "";
    renderKnowledge(out);
  } catch (e) {
    kbNote(e.message);
  } finally {
    kbBusy(false);
  }
}

async function addKnowledgeText() {
  const text = $("kb-text").value.trim();
  if (!text || !activeTeam) { kbNote("Paste some text first."); return; }
  kbBusy(true, "Adding…");
  try {
    const out = await kbSend("POST", `/api/teams/${activeTeam}/knowledge/text`,
                             { title: $("kb-title").value.trim(), text });
    $("kb-text").value = "";
    $("kb-title").value = "";
    kbNote(out.replaced ? `Updated "${out.title}".` : `Added "${out.title}".`);
    renderKnowledge(out);
  } catch (e) {
    kbNote(e.message);
  } finally {
    kbBusy(false);
  }
}

async function addKnowledgeUrl() {
  const url = $("kb-url").value.trim();
  if (!url || !activeTeam) { kbNote("Enter a web address first."); return; }
  kbBusy(true, "Fetching the page…");
  try {
    const out = await kbSend("POST", `/api/teams/${activeTeam}/knowledge/url`, { url });
    $("kb-url").value = "";
    kbNote(out.replaced ? `Updated "${out.title}".` : `Added "${out.title}".`);
    renderKnowledge(out);
  } catch (e) {
    kbNote(e.message);
  } finally {
    kbBusy(false);
  }
}

async function removeKnowledgeDoc(id, btn) {
  btn.disabled = true;
  try {
    renderKnowledge(await kbSend("DELETE", `/api/teams/${activeTeam}/knowledge/${id}`));
    kbNote("");
  } catch (e) {
    btn.disabled = false;
    kbNote(e.message);
  }
}

async function saveKnowledgeAgents() {
  const agents = {};
  $("kb-agents").querySelectorAll("input[type=checkbox]").forEach(cb => { agents[cb.value] = cb.checked; });
  try {
    renderKnowledge(await kbSend("PUT", `/api/teams/${activeTeam}/knowledge/grants`, { agents }));
    kbNote("Saved. This is kept as a version of the team.");
  } catch (e) {
    kbNote(e.message);
  }
}

async function searchKnowledge() {
  const q = $("kb-q").value.trim();
  const box = $("kb-results");
  box.textContent = "";
  if (!q || !activeTeam) return;
  try {
    const out = await (await api(`/api/teams/${activeTeam}/knowledge/search?q=${encodeURIComponent(q)}`)).json();
    if (!out.results.length) {
      box.append(el("div", "Nothing matches. Try other keywords.", "label"));
      return;
    }
    out.results.forEach(r => {
      const hit = el("div", "", "kb-hit");
      hit.append(el("b", r.title + (r.section ? ` · ${r.section}` : "")));
      hit.append(el("div", r.text, "kb-hit-text"));
      box.append(hit);
    });
  } catch (e) {
    kbNote(e.message);
  }
}

function openKnowledgePop() {
  kbNote("");
  loadKnowledge();
  togglePop($("knowledge-pop"), $("btn-knowledge"));
}
