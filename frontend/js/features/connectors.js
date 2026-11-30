
let connectorList = [];
const connectorBusy = new Set();
const connectorSeen = {};
const CONN_WORDS = { ok: "Connected", wait: "Connecting\u2026", bad: "Not connected", idle: "No tools yet" };

function connState(s) {
  if (connectorBusy.has(s.id)) return "wait";
  if (s.last_error) return "bad";
  return s.tools.length ? "ok" : "idle";
}

function connStatus(state, just) {
  const link = el("span", "", "cn-link");
  link.dataset.state = state;
  link.setAttribute("aria-hidden", "true");
  const chip = el("span", "", "cn-status");
  chip.dataset.state = state;
  chip.setAttribute("role", "status");
  chip.append(document.createElement("i"), document.createTextNode(CONN_WORDS[state]));
  if (just) { link.classList.add("just"); chip.classList.add("just"); }
  return [link, chip];
}

function connSummary(states) {
  const b = $("btn-connectors");
  if (!b) return;
  const pick = ["wait", "bad", "ok"].find(k => states.includes(k));
  if (pick) b.dataset.state = pick; else delete b.dataset.state;
}

function jsend(method, path, body) {
  return api(path, {
    method, headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body || {}),
  }).then(r => r.json());
}

function connectorNote(text) { $("cn-note").textContent = text || ""; }

function renderConnectors(servers) {
  connectorList = servers || [];
  const box = $("cn-list");
  box.textContent = "";
  if (!connectorList.length) {
    box.append(el("div", "No connectors yet. Add a tool server below.", "label"));
  }
  connectorList.forEach(s => {
    const card = el("div", "", "cn-server");
    card.dataset.id = s.id;
    const head = el("div", "", "row cn-head");
    const state = connState(s);
    const just = state === "ok" && connectorSeen[s.id] && connectorSeen[s.id] !== "ok";
    connectorSeen[s.id] = state;
    head.append(el("b", s.name), ...connStatus(state, just));
    if (s.kind === "dify") head.append(el("span", " · Dify app", "label"));
    if (s.kind === "dify_kb") head.append(el("span", " · Dify knowledge base", "label"));
    const enabled = s.tools.filter(t => t.enabled).length;
    head.append(el("span", s.last_error
      ? ` · ${s.last_error}`
      : ` · ${s.tools.length} tool(s), ${enabled} on`, "label"));
    const refresh = el("button", "Refresh", "ghost");
    refresh.type = "button";
    refresh.onclick = () => refreshConnector(s.id);
    const remove = el("button", "Remove", "danger");
    remove.type = "button";
    remove.onclick = () => removeConnector(s.id);
    if (s.id !== "new") head.append(refresh, remove);
    card.append(head);
    s.tools.forEach(t => {
      const label = el("label", "", "ptt");
      label.title = t.description || t.name;
      const cb = document.createElement("input");
      cb.type = "checkbox";
      cb.value = t.key;
      cb.checked = t.enabled;
      label.append(cb, document.createTextNode(
        t.name + (t.read_only ? "" : " (can change things)")));
      card.append(label);
    });
    if (s.tools.length) {
      const save = el("button", "Save tool choices", "row");
      save.type = "button";
      save.onclick = () => saveConnectorTools(s.id);
      card.append(save);
    }
    box.append(card);
  });
  connSummary(connectorList.map(connState));
}

function renderGrants(data) {
  const box = $("cn-grants");
  box.textContent = "";
  const agents = Object.keys((data && data.agents) || {});
  const available = (data && data.available) || [];
  if (!activeTeam || !agents.length) {
    box.append(el("div", "Open a team to choose which agents use these tools.", "label"));
    return;
  }
  if (!available.length) {
    box.append(el("div", "Switch on a tool above, then give it to an agent here.", "label"));
    return;
  }
  agents.forEach(name => {
    const row = el("div", "", "cn-agent");
    row.dataset.agent = name;
    row.append(el("b", name));
    available.forEach(full => {
      const label = el("label", "", "ptt");
      const cb = document.createElement("input");
      cb.type = "checkbox";
      cb.value = full;
      cb.checked = data.agents[name].includes(full);
      label.append(cb, document.createTextNode(full.replace(/^mcp__/, "").replace("__", " · ")));
      row.append(label);
    });
    box.append(row);
  });
  const save = el("button", "Save who can use what", "row");
  save.id = "cn-grants-save";
  save.type = "button";
  save.onclick = saveGrants;
  box.append(save);
}

async function loadConnectors() {
  try {
    renderConnectors((await (await api("/api/mcp/servers")).json()).servers);
  } catch (e) {
    renderConnectors([]);
    connectorNote(e.message);
  }
  await loadGrants();
}

async function loadGrants() {
  if (!activeTeam) { renderGrants(null); return; }
  try {
    renderGrants(await (await api(`/api/mcp/teams/${activeTeam}/grants`)).json());
  } catch {
    renderGrants(null);
  }
}

function openConnectorsPop() {
  connectorNote("");
  loadConnectors();
  togglePop($("connectors-pop"), $("btn-connectors"));
}

async function addConnector() {
  const btn = $("cn-add");
  btn.disabled = true;
  connectorNote("Connecting…");
  connectorBusy.add("new");
  renderConnectors(connectorList.filter(x => x.id !== "new").concat([
    { id: "new", name: $("cn-name").value.trim() || "New connector", tools: [], last_error: "" }]));
  try {
    const body = { name: $("cn-name").value.trim(), url: $("cn-url").value.trim(),
                   header_name: $("cn-header").value.trim() };
    const secret = $("cn-secret").value;
    if (secret) body.header_value = secret;
    if ($("cn-dify").checked) body.kind = "dify";
    if ($("cn-kb").checked) {
      body.kind = "dify_kb";
      body.dataset_id = $("cn-dataset").value.trim();
    }
    const res = await jpost("/api/mcp/servers", body);
    $("cn-secret").value = "";
    $("cn-name").value = "";
    $("cn-url").value = "";
    $("cn-dataset").value = "";
    connectorNote(res.last_error ? `Saved, but: ${res.last_error}`
      : `Connected. ${res.tools.length} tool(s) found.`);
    await loadConnectors();
  } catch (e) {
    connectorNote(e.message);
  } finally {
    connectorBusy.delete("new");
    btn.disabled = false;
    await loadConnectors();
  }
}

async function refreshConnector(id) {
  connectorNote("Refreshing…");
  connectorBusy.add(id);
  renderConnectors(connectorList);
  try {
    const res = await jpost(`/api/mcp/servers/${id}/refresh`, {});
    connectorNote(res.last_error || "Up to date.");
  } catch (e) {
    connectorNote(e.message);
  } finally {
    connectorBusy.delete(id);
    await loadConnectors();
  }
}

async function removeConnector(id) {
  try {
    await jsend("DELETE", `/api/mcp/servers/${id}`);
    connectorNote("Removed. Agents that used its tools can no longer call them.");
    await loadConnectors();
  } catch (e) {
    connectorNote(e.message);
  }
}

async function saveConnectorTools(id) {
  const card = [...document.querySelectorAll(".cn-server")].find(c => c.dataset.id === id);
  if (!card) return;
  const enabled = [...card.querySelectorAll("input:checked")].map(i => i.value);
  try {
    await jsend("PUT", `/api/mcp/servers/${id}/tools`, { enabled });
    connectorNote(`Saved. ${enabled.length} tool(s) on.`);
    await loadConnectors();
  } catch (e) {
    connectorNote(e.message);
  }
}

async function saveGrants() {
  if (!activeTeam) return;
  const agents = {};
  document.querySelectorAll("#cn-grants .cn-agent").forEach(row => {
    agents[row.dataset.agent] = [...row.querySelectorAll("input:checked")].map(i => i.value);
  });
  try {
    await jsend("PUT", `/api/mcp/teams/${activeTeam}/grants`, { agents });
    connectorNote("Saved. These agents can now use the tools you chose.");
    await loadGrants();
  } catch (e) {
    connectorNote(e.message);
  }
}
