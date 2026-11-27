// Team settings drawer. The settings that used to open as seven separate
// floating popovers (schedule, webhook, approvals, tests, connectors, plus
// download and delete) now live as tabs in one drawer beside the trace.
//
// It reuses the existing elements: the popovers become panes and the old
// buttons become the tabs, so every handler and every id keeps working.
// togglePop() is taught one rule: a pane opens the drawer instead of floating.

const DRAWER_PANES = [
  { pop: "schedule-pop",   tab: "btn-schedule",   label: "Schedule",
    sub: "Run this team on a timetable" },
  { pop: "webhook-pop",    tab: "btn-webhook",    label: "Triggers",
    sub: "Start it from outside, and send results out" },
  { pop: "approval-pop",   tab: "btn-approvals",  label: "Approvals",
    sub: "Agents that wait for your OK" },
  { pop: "tests-pop",      tab: "btn-tests",      label: "Tests",
    sub: "Check it still does its job" },
  { pop: "connectors-pop", tab: "btn-connectors", label: "Connectors",
    sub: "Tool servers its agents can use" },
  { pop: "knowledge-pop",  tab: "btn-knowledge",  label: "Knowledge",
    sub: "Documents its agents can search" },
  { pop: "limits-pop",     tab: "btn-limits",     label: "Limits",
    sub: "Stop runs that take too long or cost too much" },
  { pop: "memory-pop",     tab: "btn-memory",     label: "Memory",
    sub: "What this team keeps between runs" },
  { pop: "telegram-pane",  tab: "tab-telegram",   label: "Telegram",
    sub: "Give tasks to this team from a Telegram chat" },
  { pop: "builderbot-pane", tab: "tab-builderbot", label: "Builder bot",
    sub: "Chat with a Telegram bot to build and run teams (works for your whole account)" },
  { pop: "messenger-pane", tab: "tab-messenger", label: "Messenger",
    sub: "Give tasks to this team from Facebook Messenger" },
  { pop: "models-pane",    tab: "tab-models",     label: "Models",
    sub: "Which model each agent runs on, and what it costs" },
  { pop: "org-pane",       tab: "tab-org",        label: "Org chart",
    sub: "Who leads whom, and which department each agent is in" },
  { pop: "general-pane",   tab: "tab-general",    label: "Team",
    sub: "Switch off, copy, export or delete this team" },
];

let drawerCurrent = "schedule-pop";

function drawerEl() { return document.getElementById("drawer"); }

// Switch the team off, or copy it under a new name.
function buildTeamLife() {
  const box = document.createElement("div");
  box.className = "team-life";
  box.innerHTML = `
    <label class="check">
      <input type="checkbox" id="team-active" checked />
      This team takes work
    </label>
    <p class="hint" id="team-active-note">Switch it off to pause it: no runs,
    schedule or webhook until you turn it back on.</p>
    <label>Copy this team as
      <input type="text" id="clone-name" placeholder="New team name" maxlength="80" />
    </label>
    <div class="row">
      <button type="button" class="ghost" id="btn-clone-team">Make a copy</button>
      <span class="grow" id="clone-note"></span>
    </div>`;
  const active = box.querySelector("#team-active");
  const note = box.querySelector("#team-active-note");
  active.onchange = async () => {
    if (!activeTeam) return;
    active.disabled = true;
    try {
      await api(`/api/teams/${activeTeam}/active`, {
        method: "PATCH", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ active: active.checked }),
      });
      note.textContent = active.checked
        ? "On. It can run again."
        : "Off. It will not run until you turn it back on.";
      if (typeof refreshTeams === "function") refreshTeams();
    } catch (e) { active.checked = !active.checked; note.textContent = e.message; }
    finally { active.disabled = false; }
  };
  const btn = box.querySelector("#btn-clone-team");
  const cnote = box.querySelector("#clone-note");
  btn.onclick = async () => {
    const name = box.querySelector("#clone-name").value.trim();
    if (!activeTeam) return;
    if (!name) { cnote.textContent = "Give the copy a name."; return; }
    btn.disabled = true; cnote.textContent = "Copying…";
    try {
      const r = await api(`/api/teams/${activeTeam}/clone`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name }),
      });
      const out = await r.json();
      cnote.textContent = out.created
        ? `Created ${name}. Pick it from the team list.`
        : "Could not copy: " + ((out.issues || []).map(i => i.message).join("; ") || "unknown problem");
      if (out.created && typeof refreshTeams === "function") refreshTeams();
    } catch (e) { cnote.textContent = e.message || "Could not copy the team."; }
    finally { btn.disabled = false; }
  };
  return box;
}

// Who else can use this team, and what has happened to it lately.
function buildSharing() {
  const box = document.createElement("div");
  box.className = "team-share";
  box.innerHTML = `
    <h4>Sharing</h4>
    <p class="hint" id="share-role"></p>
    <ul class="share-list" id="share-list"></ul>
    <div class="row" id="share-form">
      <input type="text" id="share-user" placeholder="Username" maxlength="40" />
      <select id="share-level">
        <option value="viewer">Can view</option>
        <option value="operator">Can run and approve</option>
      </select>
      <button type="button" class="ghost" id="btn-share">Share</button>
    </div>
    <span class="grow" id="share-note"></span>
    <h4>Activity</h4>
    <ul class="share-list" id="audit-list"></ul>`;
  box.querySelector("#btn-share").onclick = async () => {
    const user = box.querySelector("#share-user").value.trim();
    const note = box.querySelector("#share-note");
    if (!activeTeam) return;
    if (!user) { note.textContent = "Type the username to share with."; return; }
    try {
      await api(`/api/teams/${activeTeam}/members/${encodeURIComponent(user)}`, {
        method: "PUT", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ role: box.querySelector("#share-level").value }),
      });
      box.querySelector("#share-user").value = "";
      note.textContent = `Shared with ${user}.`;
      syncSharing();
    } catch (e) { note.textContent = e.message || "Could not share."; }
  };
  return box;
}

async function syncSharing() {
  const list = document.getElementById("share-list");
  if (!list || !activeTeam) return;
  try {
    const m = await (await api(`/api/teams/${activeTeam}/members`)).json();
    const owner = m.role === "owner";
    document.getElementById("share-role").textContent = owner
      ? "You own this team."
      : `Shared with you by ${m.owner || "its owner"} as ${m.role}.`;
    document.getElementById("share-form").hidden = !owner;
    list.innerHTML = (m.members || []).length
      ? m.members.map(x => `<li>${esc(x.username)} · ${esc(x.role)}
          <button type="button" class="ghost" data-user="${esc(x.username)}">Remove</button></li>`).join("")
      : (owner ? `<li class="hint">Not shared with anyone.</li>` : "");
    list.querySelectorAll("button[data-user]").forEach(b => b.onclick = async () => {
      await api(`/api/teams/${activeTeam}/members/${encodeURIComponent(b.dataset.user)}`, { method: "DELETE" });
      syncSharing();
    });
    const a = await (await api(`/api/audit?limit=12&team_id=${activeTeam}`)).json();
    document.getElementById("audit-list").innerHTML = (a.events || []).length
      ? a.events.map(e => `<li>${esc(e.username || "-")} · ${esc(e.action)}${e.target ? " · " + esc(e.target) : ""}</li>`).join("")
      : `<li class="hint">Nothing recorded yet.</li>`;
  } catch (e) { /* leave the pane as it was */ }
}

async function refreshTeams() {
  try {
    const t = await (await api("/api/teams")).json();
    fillTeams(t.teams || []);
  } catch (e) { /* the list stays as it was */ }
}

async function syncTeamLife() {
  const active = document.getElementById("team-active");
  if (!active || !activeTeam) return;
  try {
    const t = await (await api(`/api/teams/${activeTeam}`)).json();
    active.checked = t.active !== 0;
    syncSharing();
  } catch (e) { /* leave it as it was */ }
}

// The company as a tree: the supervisor on top, each leader above the agents
// they manage, every agent tagged with its department.
function orgNode(n) {
  const name = n.nickname || n.name;
  const kids = (n.children || []).map(orgNode).join("");
  return `<li><div class="org-card${n.active === false ? " off" : ""}">
      <strong>${esc(name)}</strong>
      <span class="org-dept">${esc(n.department)}</span>
      <span class="org-role">${esc((n.role || "").slice(0, 80))}</span>
    </div>${kids ? `<ul>${kids}</ul>` : ""}</li>`;
}

function buildOrgPane() {
  const pane = document.createElement("div");
  pane.id = "org-pane";
  pane.className = "pane org-pane";
  pane.hidden = true;
  pane.innerHTML = `<div class="org-tree" id="org-tree" tabindex="0"></div>
    <h4>Departments</h4><ul class="share-list" id="org-depts"></ul>`;
  return pane;
}

async function syncOrg() {
  const tree = document.getElementById("org-tree");
  if (!tree || !activeTeam) return;
  try {
    const o = await (await api(`/api/teams/${activeTeam}/org`)).json();
    tree.innerHTML = `<ul>${orgNode(o.root)}</ul>`;
    document.getElementById("org-depts").innerHTML = (o.departments || [])
      .map(d => `<li><strong>${esc(d.name)}</strong> · ${d.agents.map(esc).join(", ")}</li>`).join("");
  } catch (e) { tree.textContent = "Could not load the org chart."; }
}

// Choose how this team's models are picked and see the result per agent.
function buildModelsPane() {
  const pane = document.createElement("div");
  pane.id = "models-pane";
  pane.className = "pane models-pane";
  pane.hidden = true;
  pane.innerHTML = `
    <label>How should models be chosen?
      <select id="model-policy">
        <option value="manual">By hand: each agent uses the model it was given</option>
        <option value="cheapest">Cheapest that is good enough</option>
        <option value="balanced">Balanced: a little more than enough</option>
        <option value="best">Best available</option>
      </select>
    </label>
    <p class="hint" id="model-note"></p>
    <table class="model-table" id="model-plan"></table>
    <p class="hint" id="model-total"></p>`;
  pane.querySelector("#model-policy").onchange = async e => {
    if (!activeTeam) return;
    const note = pane.querySelector("#model-note");
    try {
      const r = await api(`/api/teams/${activeTeam}/models`, {
        method: "PUT", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ policy: e.target.value }),
      });
      renderModels(await r.json());
      note.textContent = "Saved. It applies from the next run.";
    } catch (err) { note.textContent = err.message || "Could not save that."; syncModels(); }
  };
  return pane;
}

function renderModels(d) {
  const sel = document.getElementById("model-policy");
  if (sel) sel.value = d.policy;
  const t = document.getElementById("model-plan");
  if (!t) return;
  t.innerHTML = `<thead><tr><th>Agent</th><th>Model</th><th>About per run</th></tr></thead><tbody>`
    + (d.agents || []).map(a => `<tr>
        <td>${esc(a.agent)}</td>
        <td>${esc(((a.provider ? a.provider + "/" : "") + a.model) || "server default")}
          <div class="hint">${esc(a.why)}</div></td>
        <td>${a.est_run_cost == null ? "–" : "$" + a.est_run_cost.toFixed(4)}${a.estimated_price ? " ~" : ""}</td>
      </tr>`).join("") + "</tbody>";
  const total = document.getElementById("model-total");
  if (total) total.textContent = `About $${(d.est_run_cost || 0).toFixed(4)} per run. ${d.note || ""}`
    + (d.agents.some(a => a.estimated_price) ? " A ~ marks a price nobody has confirmed." : "");
}

async function syncModels() {
  if (!activeTeam || !document.getElementById("model-plan")) return;
  try { renderModels(await (await api(`/api/teams/${activeTeam}/models`)).json()); }
  catch (e) { const n = document.getElementById("model-note"); if (n) n.textContent = e.message; }
}

function buildTelegramPane() {
  const pane = document.createElement("div");
  pane.id = "telegram-pane";
  pane.className = "pane telegram-pane";
  pane.hidden = true;
  pane.innerHTML = `
    <div id="tg-connect">
      <p class="hint">Create a bot by messaging @BotFather in Telegram, then paste its token here.</p>
      <div class="row">
        <input type="password" id="tg-token" placeholder="Bot token" autocomplete="off" />
        <button type="button" class="ghost" id="tg-save">Connect</button>
      </div>
      <p class="hint">Or let me make the bot for you through your builder bot.</p>
      <div class="row"><button type="button" class="ghost" id="tg-auto">Create the bot for me</button></div>
      <div class="teambot" id="tg-auto-card" hidden></div>
    </div>
    <div id="tg-linked" hidden>
      <p id="tg-state"></p>
      <ul class="share-list" id="tg-chats"></ul>
      <p class="hint" id="tg-code" role="status"></p>
      <div class="row">
        <button type="button" class="ghost" id="tg-pair">Link a chat</button>
        <button type="button" class="ghost" id="tg-toggle"></button>
        <button type="button" class="ghost" id="tg-drop">Disconnect</button>
      </div>
    </div>
    <p class="hint" id="tg-note" role="status"></p>`;
  const note = pane.querySelector("#tg-note");
  const go = async (path, opt = {}) => {
    if (!activeTeam) return null;
    note.textContent = "";
    try {
      const r = await api(`/api/teams/${activeTeam}/telegram${path}`, opt);
      return await r.json();
    } catch (e) { note.textContent = e.message || "That did not work."; return null; }
  };
  const json = body => ({ headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  pane.querySelector("#tg-save").onclick = async () => {
    const token = pane.querySelector("#tg-token").value.trim();
    if (!token) { note.textContent = "Paste the bot token first."; return; }
    const d = await go("", { method: "PUT", ...json({ token }) });
    if (d) { pane.querySelector("#tg-token").value = ""; renderTelegram(d); }
  };
  pane.querySelector("#tg-auto").onclick = () => {
    if (!activeTeam) return;
    const card = pane.querySelector("#tg-auto-card");
    card.hidden = false;
    teamBotStart(activeTeam, card);
  };
  pane.querySelector("#tg-pair").onclick = async () => {
    const d = await go("/pair", { method: "POST" });
    if (d) pane.querySelector("#tg-code").textContent =
      `Open @${d.bot} in Telegram and send: /start ${d.code}  (works once, for ${Math.round(d.expires_in / 60)} minutes)`;
  };
  pane.querySelector("#tg-toggle").onclick = async e => {
    const d = await go(e.target.dataset.on === "1" ? "/disable" : "/enable", { method: "POST" });
    if (d) renderTelegram(d);
  };
  pane.querySelector("#tg-drop").onclick = async () => {
    const d = await go("", { method: "DELETE" });
    if (d) { pane.querySelector("#tg-code").textContent = ""; renderTelegram(d); }
  };
  pane.querySelector("#tg-chats").onclick = async e => {
    const id = e.target.dataset && e.target.dataset.chat;
    if (!id) return;
    const d = await go(`/chats/${encodeURIComponent(id)}`, { method: "DELETE" });
    if (d) renderTelegram(d);
  };
  return pane;
}

function renderTelegram(d) {
  const $ = id => document.getElementById(id);
  if (!$("tg-connect")) return;
  $("tg-connect").hidden = !!d.configured;
  $("tg-linked").hidden = !d.configured;
  if (!d.configured) return;
  $("tg-state").textContent = `Bot @${d.bot} is ${d.enabled ? "listening" : "off"}.`
    + (d.error ? ` Last problem: ${d.error}` : "");
  $("tg-chats").innerHTML = d.chats.length
    ? d.chats.map(c => `<li>${esc(c.name)}
        <button type="button" class="ghost" data-chat="${esc(String(c.id))}">Unlink</button></li>`).join("")
    : `<li class="hint">No chat is linked yet.</li>`;
  const t = $("tg-toggle");
  t.textContent = d.enabled ? "Turn off" : "Turn on";
  t.dataset.on = d.enabled ? "1" : "0";
}

async function syncTelegram() {
  if (!activeTeam || !document.getElementById("tg-connect")) return;
  try { renderTelegram(await (await api(`/api/teams/${activeTeam}/telegram`)).json()); }
  catch (e) { const n = document.getElementById("tg-note"); if (n) n.textContent = e.message; }
}

function buildMessengerPane() {
  const pane = document.createElement("div");
  pane.id = "messenger-pane";
  pane.className = "pane telegram-pane";
  pane.hidden = true;
  pane.innerHTML = `
    <div id="ms-connect">
      <p class="hint">Use a Facebook Page and a Meta app from the Meta developer console. Paste the Page access token and the app secret.</p>
      <div class="row"><input type="password" id="ms-token" placeholder="Page access token" autocomplete="off" /></div>
      <div class="row">
        <input type="password" id="ms-secret" placeholder="App secret" autocomplete="off" />
        <button type="button" class="ghost" id="ms-save">Connect</button>
      </div>
    </div>
    <div id="ms-linked" hidden>
      <p id="ms-state"></p>
      <p class="hint">In Meta's console set the webhook to this address, with this verify token, and subscribe to messages.</p>
      <p id="ms-hook"></p>
      <ul class="share-list" id="ms-people"></ul>
      <p class="hint" id="ms-code" role="status"></p>
      <div class="row">
        <button type="button" class="ghost" id="ms-pair">Link a person</button>
        <button type="button" class="ghost" id="ms-toggle"></button>
        <button type="button" class="ghost" id="ms-drop">Disconnect</button>
      </div>
    </div>
    <p class="hint" id="ms-note" role="status"></p>`;
  const note = pane.querySelector("#ms-note");
  const go = async (path, opt = {}) => {
    if (!activeTeam) return null;
    note.textContent = "";
    try {
      const r = await api(`/api/teams/${activeTeam}/messenger${path}`, opt);
      return await r.json();
    } catch (e) { note.textContent = e.message || "That did not work."; return null; }
  };
  const json = body => ({ headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  pane.querySelector("#ms-save").onclick = async () => {
    const token = pane.querySelector("#ms-token").value.trim();
    const app_secret = pane.querySelector("#ms-secret").value.trim();
    if (!token || !app_secret) { note.textContent = "Fill in both fields first."; return; }
    const d = await go("", { method: "PUT", ...json({ token, app_secret }) });
    if (d) { for (const id of ["ms-token", "ms-secret"]) pane.querySelector("#" + id).value = ""; renderMessenger(d); }
  };
  pane.querySelector("#ms-pair").onclick = async () => {
    const d = await go("/pair", { method: "POST" });
    if (d) pane.querySelector("#ms-code").textContent =
      `From Messenger, message ${d.page} and send: link ${d.code}  (works once, for ${Math.round(d.expires_in / 60)} minutes)`;
  };
  pane.querySelector("#ms-toggle").onclick = async e => {
    const d = await go(e.target.dataset.on === "1" ? "/disable" : "/enable", { method: "POST" });
    if (d) renderMessenger(d);
  };
  pane.querySelector("#ms-drop").onclick = async () => {
    const d = await go("", { method: "DELETE" });
    if (d) { pane.querySelector("#ms-code").textContent = ""; renderMessenger(d); }
  };
  pane.querySelector("#ms-people").onclick = async e => {
    const id = e.target.dataset && e.target.dataset.person;
    if (!id) return;
    const d = await go(`/people/${encodeURIComponent(id)}`, { method: "DELETE" });
    if (d) renderMessenger(d);
  };
  return pane;
}

function renderMessenger(d) {
  const $ = id => document.getElementById(id);
  if (!$("ms-connect")) return;
  $("ms-connect").hidden = !!d.configured;
  $("ms-linked").hidden = !d.configured;
  if (!d.configured) return;
  $("ms-state").textContent = `${d.page} is ${d.enabled ? "answering" : "off"}.`
    + (d.error ? ` Last problem: ${d.error}` : "");
  $("ms-hook").innerHTML = `Webhook: <code>${esc(d.webhook_url)}</code><br>Verify token: <code>${esc(d.verify_token)}</code>`;
  $("ms-people").innerHTML = d.people.length
    ? d.people.map(n => `<li>${esc(n.name)}
        <button type="button" class="ghost" data-person="${esc(String(n.id))}">Unlink</button></li>`).join("")
    : `<li class="hint">Nobody is linked yet.</li>`;
  const t = $("ms-toggle");
  t.textContent = d.enabled ? "Turn off" : "Turn on";
  t.dataset.on = d.enabled ? "1" : "0";
}

async function syncMessenger() {
  if (!activeTeam || !document.getElementById("ms-connect")) return;
  try { renderMessenger(await (await api(`/api/teams/${activeTeam}/messenger`)).json()); }
  catch (e) { const n = document.getElementById("ms-note"); if (n) n.textContent = e.message; }
}

function buildBuilderBotPane() {
  const pane = document.createElement("div");
  pane.id = "builderbot-pane";
  pane.className = "pane telegram-pane";
  pane.hidden = true;
  pane.innerHTML = `
    <div id="bb-connect">
      <p class="hint">Chat with a Telegram bot to describe a team, build it and run it. Create a separate bot with @BotFather (not a team's bot) and paste its token here. To let it make a bot for each new team, also switch on Bot Management Mode for it in @BotFather.</p>
      <div class="row">
        <input type="password" id="bb-token" placeholder="Bot token" autocomplete="off" />
        <button type="button" class="ghost" id="bb-save">Connect</button>
      </div>
    </div>
    <div id="bb-linked" hidden>
      <p id="bb-state"></p>
      <ul class="share-list" id="bb-chats"></ul>
      <p class="hint" id="bb-code" role="status"></p>
      <div class="row">
        <button type="button" class="ghost" id="bb-pair">Link a chat</button>
        <button type="button" class="ghost" id="bb-toggle"></button>
        <button type="button" class="ghost" id="bb-drop">Disconnect</button>
      </div>
    </div>
    <p class="hint" id="bb-note" role="status"></p>`;
  const note = pane.querySelector("#bb-note");
  const go = async (path, opt = {}) => {
    note.textContent = "";
    try {
      const r = await api(`/api/builder-bot${path}`, opt);
      return await r.json();
    } catch (e) { note.textContent = e.message || "That did not work."; return null; }
  };
  const json = body => ({ headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  pane.querySelector("#bb-save").onclick = async () => {
    const token = pane.querySelector("#bb-token").value.trim();
    if (!token) { note.textContent = "Paste the bot token first."; return; }
    const d = await go("", { method: "PUT", ...json({ token }) });
    if (d) { pane.querySelector("#bb-token").value = ""; renderBuilderBot(d); }
  };
  pane.querySelector("#bb-pair").onclick = async () => {
    const d = await go("/pair", { method: "POST" });
    if (d) pane.querySelector("#bb-code").textContent =
      `Open @${d.bot} in Telegram and send: /start ${d.code}  (works once, for ${Math.round(d.expires_in / 60)} minutes)`;
  };
  pane.querySelector("#bb-toggle").onclick = async e => {
    const d = await go(e.target.dataset.on === "1" ? "/disable" : "/enable", { method: "POST" });
    if (d) renderBuilderBot(d);
  };
  pane.querySelector("#bb-drop").onclick = async () => {
    const d = await go("", { method: "DELETE" });
    if (d) { pane.querySelector("#bb-code").textContent = ""; renderBuilderBot(d); }
  };
  pane.querySelector("#bb-chats").onclick = async e => {
    const id = e.target.dataset && e.target.dataset.chat;
    if (!id) return;
    const d = await go(`/chats/${encodeURIComponent(id)}`, { method: "DELETE" });
    if (d) renderBuilderBot(d);
  };
  return pane;
}

function renderBuilderBot(d) {
  const $ = id => document.getElementById(id);
  if (!$("bb-connect")) return;
  $("bb-connect").hidden = !!d.configured;
  $("bb-linked").hidden = !d.configured;
  if (!d.configured) return;
  $("bb-state").textContent = `Bot @${d.bot} is ${d.enabled ? "listening" : "off"}.`
    + (d.error ? ` Last problem: ${d.error}` : "");
  $("bb-chats").innerHTML = d.chats.length
    ? d.chats.map(c => `<li>${esc(c.name)}
        <button type="button" class="ghost" data-chat="${esc(String(c.id))}">Unlink</button></li>`).join("")
    : `<li class="hint">No chat is linked yet.</li>`;
  const t = $("bb-toggle");
  t.textContent = d.enabled ? "Turn off" : "Turn on";
  t.dataset.on = d.enabled ? "1" : "0";
}

async function syncBuilderBot() {
  if (!document.getElementById("bb-connect")) return;
  try { renderBuilderBot(await (await api("/api/builder-bot")).json()); }
  catch (e) { const n = document.getElementById("bb-note"); if (n) n.textContent = e.message; }
}

const WORKFLOW_HINTS = {
  auto: "The supervisor decides: work that does not depend on other work goes out together.",
  sequential: "One teammate at a time, in order, each using the last result.",
  parallel: "Every teammate that can start now works at once, then the results are combined.",
};

function buildWorkflow() {
  const box = document.createElement("div");
  box.className = "workflow";
  box.innerHTML = `
    <label for="team-workflow">How the agents work together</label>
    <select id="team-workflow">
      <option value="auto">Let the supervisor decide</option>
      <option value="sequential">One after another</option>
      <option value="parallel">All at once</option>
    </select>
    <p class="hint" id="team-workflow-hint"></p>`;
  const sel = box.querySelector("#team-workflow");
  const hint = box.querySelector("#team-workflow-hint");
  hint.textContent = WORKFLOW_HINTS.auto;
  sel.onchange = async () => {
    if (!activeTeam) return;
    sel.disabled = true;
    try {
      const r = await (await api(`/api/teams/${activeTeam}/workflow`, {
        method: "PUT", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ workflow: sel.value }),
      })).json();
      sel.value = r.workflow;
      hint.textContent = WORKFLOW_HINTS[r.workflow] || "";
    } catch (e) { hint.textContent = e.message; }
    finally { sel.disabled = false; }
  };
  return box;
}

async function syncWorkflow() {
  const sel = document.getElementById("team-workflow");
  if (!sel || !activeTeam) return;
  try {
    const r = await (await api(`/api/teams/${activeTeam}/workflow`)).json();
    sel.value = r.workflow;
    document.getElementById("team-workflow-hint").textContent = WORKFLOW_HINTS[r.workflow] || "";
  } catch (e) { document.getElementById("team-workflow-hint").textContent = e.message; }
}

const LEARNING_HINTS = {
  auto: "Feedback you leave on a run is used by the team right away.",
  review: "Feedback with words waits here until you approve it. Only approved feedback reaches the team.",
};

function buildLearning() {
  const box = document.createElement("div");
  box.className = "workflow learning";
  box.innerHTML = `
    <label for="team-learning">What the team learns from feedback</label>
    <select id="team-learning">
      <option value="auto">Use feedback right away</option>
      <option value="review">I approve it first</option>
    </select>
    <p class="hint" id="team-learning-hint"></p>
    <ul class="lessons" id="team-lessons"></ul>`;
  const sel = box.querySelector("#team-learning");
  sel.onchange = async () => {
    if (!activeTeam) return;
    sel.disabled = true;
    try {
      renderLearning(await (await api(`/api/teams/${activeTeam}/learning`, {
        method: "PUT", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ mode: sel.value }),
      })).json());
    } catch (e) { box.querySelector("#team-learning-hint").textContent = e.message; }
    finally { sel.disabled = false; }
  };
  return box;
}

function renderLearning(r) {
  const sel = document.getElementById("team-learning");
  const list = document.getElementById("team-lessons");
  if (!sel || !list) return;
  sel.value = r.mode;
  const waiting = r.pending ? ` ${r.pending} waiting for you.` : "";
  document.getElementById("team-learning-hint").textContent = (LEARNING_HINTS[r.mode] || "") + waiting;
  list.replaceChildren();
  r.lessons.forEach(l => {
    const li = document.createElement("li");
    li.className = "lesson " + l.status;
    const txt = document.createElement("span");
    txt.textContent = (l.rating > 0 ? "Liked: " : "Not good: ") + l.comment;
    li.append(txt);
    const decide = async (status) => {
      try {
        await api(`/api/teams/${activeTeam}/lessons/${l.run_id}`, {
          method: "PATCH", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ status }),
        });
        syncLearning();
      } catch (e) { document.getElementById("team-learning-hint").textContent = e.message; }
    };
    if (l.status === "pending") {
      const ok = document.createElement("button"); ok.textContent = "Approve"; ok.onclick = () => decide("approved");
      const no = document.createElement("button"); no.className = "ghost"; no.textContent = "Reject"; no.onclick = () => decide("rejected");
      li.append(ok, no);
    } else {
      const tag = document.createElement("em"); tag.textContent = l.status === "approved" ? "Used" : "Rejected";
      const flip = document.createElement("button"); flip.className = "ghost";
      flip.textContent = l.status === "approved" ? "Stop using" : "Use anyway";
      flip.onclick = () => decide(l.status === "approved" ? "rejected" : "approved");
      li.append(tag, flip);
    }
    list.append(li);
  });
}

async function syncLearning() {
  if (!document.getElementById("team-learning") || !activeTeam) return;
  try { renderLearning(await (await api(`/api/teams/${activeTeam}/learning`)).json()); }
  catch (e) { document.getElementById("team-learning-hint").textContent = e.message; }
}

function buildGeneralPane() {
  const pane = document.createElement("div");
  pane.id = "general-pane";
  pane.className = "pane general-pane";
  pane.hidden = true;
  const p = document.createElement("p");
  p.textContent = "Download this team's setup as a file, or remove the team and its history.";
  pane.append(p);
  pane.append(buildTeamLife());
  pane.append(buildWorkflow());
  pane.append(buildLearning());
  pane.append(buildSharing());
  ["btn-export", "btn-del-team"].forEach(id => {
    const b = document.getElementById(id);
    if (b) pane.append(b);
  });
  return pane;
}

function initDrawer() {
  const d = drawerEl();
  if (!d || d.dataset.ready) return;
  d.dataset.ready = "1";
  const tabs = d.querySelector(".drawer-tabs");
  const body = d.querySelector(".drawer-body");
  const general = buildGeneralPane();
  const org = buildOrgPane();
  const orgTab = document.createElement("button");
  orgTab.id = "tab-org";
  orgTab.type = "button";
  const models = buildModelsPane();
  const modelsTab = document.createElement("button");
  modelsTab.id = "tab-models";
  modelsTab.type = "button";
  const telegram = buildTelegramPane();
  const telegramTab = document.createElement("button");
  telegramTab.id = "tab-telegram";
  telegramTab.type = "button";
  const builderbot = buildBuilderBotPane();
  const builderbotTab = document.createElement("button");
  builderbotTab.id = "tab-builderbot";
  builderbotTab.type = "button";
  const messenger = buildMessengerPane();
  const messengerTab = document.createElement("button");
  messengerTab.id = "tab-messenger";
  messengerTab.type = "button";
  const extra = { "org-pane": [orgTab, org], "models-pane": [modelsTab, models],
                  "telegram-pane": [telegramTab, telegram],
                  "builderbot-pane": [builderbotTab, builderbot],
                  "messenger-pane": [messengerTab, messenger] };
  const generalTab = document.createElement("button");
  generalTab.id = "tab-general";
  generalTab.type = "button";
  generalTab.textContent = "Team";
  DRAWER_PANES.forEach(p => {
    const tab = document.getElementById(p.tab)
      || (extra[p.pop] ? extra[p.pop][0] : generalTab);
    const pane = document.getElementById(p.pop)
      || (extra[p.pop] ? extra[p.pop][1] : general);
    tab.classList.remove("ghost", "danger");
    tab.removeAttribute("style");
    tab.textContent = p.label;
    tab.setAttribute("role", "tab");
    tab.setAttribute("aria-selected", "false");
    tab.dataset.pane = p.pop;
    tabs.append(tab);
    pane.hidden = true;
    pane.setAttribute("role", "tabpanel");
    pane.removeAttribute("aria-label");
    body.append(pane);
  });
  generalTab.onclick = () => { showPanel(general); syncTeamLife(); syncWorkflow(); syncLearning(); };
  orgTab.onclick = () => { showPanel(org); syncOrg(); };
  modelsTab.onclick = () => { showPanel(models); syncModels(); };
  telegramTab.onclick = () => { showPanel(telegram); syncTelegram(); };
  builderbotTab.onclick = () => { showPanel(builderbot); syncBuilderBot(); };
  messengerTab.onclick = () => { showPanel(messenger); syncMessenger(); };
  document.getElementById("drawer-close").onclick = closeDrawer;
  const gear = document.getElementById("btn-settings");
  if (gear) gear.onclick = toggleDrawer;
  d.addEventListener("keydown", e => { if (e.key === "Escape") { e.stopPropagation(); closeDrawer(); } });
}

function showPanel(pane) {
  const d = drawerEl();
  if (!d) return;
  drawerCurrent = pane.id;
  const meta = DRAWER_PANES.find(p => p.pop === pane.id) || DRAWER_PANES[0];
  d.querySelectorAll(".drawer-body > *").forEach(p => { p.hidden = p !== pane; });
  d.querySelectorAll(".drawer-tabs button").forEach(t =>
    t.setAttribute("aria-selected", String(t.dataset.pane === pane.id)));
  document.getElementById("drawer-title").textContent = meta.label;
  document.getElementById("drawer-sub").textContent = meta.sub;
  const wasOpen = d.classList.contains("open");
  d.classList.add("open");
  const gear = document.getElementById("btn-settings");
  if (gear) gear.setAttribute("aria-expanded", "true");
  if (!wasOpen) {
    const t = d.querySelector('.drawer-tabs [aria-selected="true"]');
    if (t) t.focus({ preventScroll: true });
  }
}

function openDrawer() {
  const d = drawerEl();
  if (!d) return;
  const tab = d.querySelector(`.drawer-tabs [data-pane="${drawerCurrent}"]`)
           || d.querySelector(".drawer-tabs button");
  if (tab) tab.click();   // the tab's own handler loads that pane's data
}

function closeDrawer() {
  const d = drawerEl();
  if (!d || !d.classList.contains("open")) return;
  d.classList.remove("open");
  const gear = document.getElementById("btn-settings");
  if (gear) { gear.setAttribute("aria-expanded", "false"); gear.focus({ preventScroll: true }); }
}

function toggleDrawer() {
  const d = drawerEl();
  if (d && d.classList.contains("open")) closeDrawer(); else openDrawer();
}

// A pane opens the drawer rather than floating next to a button.
(function () {
  const floating = typeof togglePop === "function" ? togglePop : null;
  window.togglePop = function (pop, anchor, side) {
    if (pop && drawerEl() && pop.closest && pop.closest(".drawer")) { showPanel(pop); return; }
    if (floating) return floating(pop, anchor, side);
  };
})();

// Switching modes cross-fades where the browser can, and never when the
// person has asked for less motion. Leaving Run closes the drawer.
(function () {
  if (typeof setMode !== "function") return;
  const plain = setMode;
  window.setMode = function (m) {
    if (m !== "run") closeDrawer();
    const reduce = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    if (document.startViewTransition && !reduce && m !== mode) {
      document.startViewTransition(() => plain(m));
    } else {
      plain(m);
    }
  };
})();

initDrawer();
