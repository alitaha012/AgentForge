// Forge Studio: the interactive layer on top of the existing app.
// Command palette, shortcuts, starter prompts, live-run chip, the rail's
// sliding indicator, the Chat|Team switch on small screens, and the KPI strip
// on the Dashboard. It only calls things the app already exposes (setMode,
// the settings buttons, the team selector) and never touches a request.
(function () {
  const $id = (i) => document.getElementById(i);
  const isMac = /Mac|iPhone|iPad/.test(navigator.platform || "");
  const MOD = isMac ? "⌘" : "Ctrl";
  if ($id("cmdk-hint")) $id("cmdk-hint").textContent = MOD + " K";

  // ---- page title + rail indicator ------------------------------------
  const TITLES = {
    build: "Build a team", run: "Run a team",
    dashboard: "Dashboard", admin: "Admin",
  };

  function moveIndicator() {
    const tabs = document.querySelector(".rail .tabs");
    const on = tabs && tabs.querySelector("button.on");
    if (!tabs || !on) return;
    tabs.style.setProperty("--ind-y", on.offsetTop + "px");
    tabs.style.setProperty("--ind-h", on.offsetHeight + "px");
  }

  function settle() {
    const main = document.querySelector("main");
    if (!main) return;
    main.classList.remove("settling");
    void main.offsetWidth;
    main.classList.add("settling");
    setTimeout(() => main.classList.remove("settling"), 320);
  }

  function paneLabel() {
    const b = $id("pane-right-btn");
    if (b) b.textContent = (typeof mode !== "undefined" && mode === "build") ? "Team" : "Trace";
  }

  // ---- starter prompts ------------------------------------------------
  const STARTERS = {
    build: [
      "A team that researches a market and sends me a one-page brief every morning",
      "A support team that drafts replies to customer emails for me to approve",
      "A content team that turns my notes into a weekly newsletter",
      "A finance helper that checks invoices against our price list",
    ],
    run: [
      "Brief me on today in three bullets",
      "Summarise what changed since the last run",
      "Draft this week's customer update",
      "Check the documents for anything that contradicts itself",
    ],
  };

  function fillComposer(text) {
    const box = $id("input");
    if (!box) return;
    box.value = text;
    box.dispatchEvent(new Event("input", { bubbles: true }));
    box.focus();
    box.setSelectionRange(text.length, text.length);
  }

  function addHero() {
    const chat = $id("chat");
    const m = typeof mode !== "undefined" ? mode : "build";
    if (!chat || !STARTERS[m] || chat.querySelector(".hero")) return;
    if (chat.querySelectorAll(".msg").length > 1) return;
    const hero = document.createElement("div");
    hero.className = "hero";
    const h = document.createElement("h2");
    h.textContent = m === "build" ? "What should your team get done?" : "What should the team do next?";
    const p = document.createElement("p");
    p.textContent = m === "build"
      ? "Describe the work in your own words, or start from one of these."
      : "Type a task below, or start from one of these.";
    const row = document.createElement("div");
    row.className = "starters";
    STARTERS[m].forEach((t) => {
      const c = document.createElement("button");
      c.type = "button"; c.className = "chip"; c.textContent = t;
      c.onclick = () => fillComposer(t);
      row.appendChild(c);
    });
    hero.append(h, p, row);
    chat.appendChild(hero);
  }

  function watchChat() {
    const chat = $id("chat");
    if (!chat || !window.MutationObserver) return;
    new MutationObserver(() => {
      const hero = chat.querySelector(".hero");
      const msgs = chat.querySelectorAll(".msg").length;
      if (hero && msgs > 1) hero.remove();
      else if (!hero && msgs <= 1 && !chat.querySelector(".kpis, .adm, table")) addHero();
    }).observe(chat, { childList: true });
  }

  // ---- hook the existing mode switch ----------------------------------
  function afterMode() {
    const m = typeof mode !== "undefined" ? mode : "build";
    const t = $id("page-title");
    if (t) t.textContent = TITLES[m] || "";
    moveIndicator(); paneLabel();
    const main = document.querySelector("main");
    if (main && main.dataset.pane === "right" && (m === "admin")) main.dataset.pane = "chat";
    syncPaneButtons();
    if (m === "build" || m === "run") addHero();
  }

  if (typeof window.setMode === "function") {
    const original = window.setMode;
    window.setMode = function (m) {
      const r = original.apply(this, arguments);
      // drawer.js runs the real switch inside a view transition, a frame
      // later, so look at the result once that has happened
      setTimeout(afterMode, 90);
      return r;
    };
  }

  // ---- dashboard KPI strip --------------------------------------------
  function kpiCard(n, label, live) {
    const d = document.createElement("div");
    d.className = "kpi" + (live ? " live" : "");
    const a = document.createElement("div"); a.className = "n"; a.textContent = n;
    const b = document.createElement("div"); b.className = "l"; b.textContent = label;
    d.append(a, b);
    return d;
  }

  function addKpis(runs) {
    const chat = $id("chat");
    if (!chat || !Array.isArray(runs) || chat.querySelector(".kpis.cards")) return;
    const finished = runs.filter((r) => r.status && r.status !== "running");
    const ok = finished.filter((r) => r.status === "done").length;
    const rate = finished.length ? Math.round((100 * ok) / finished.length) + "%" : "—";
    const secs = finished.map((r) => (typeof runDuration === "function" ? runDuration(r) : 0));
    const avg = secs.length ? secs.reduce((a, b) => a + b, 0) / secs.length : 0;
    const tokens = runs.reduce((a, r) => a + (Number(r.input_tokens) || 0) + (Number(r.output_tokens) || 0), 0);
    const live = runs.filter((r) => r.status === "running").length;
    const box = document.createElement("div");
    box.className = "kpis cards";
    box.append(
      kpiCard(String(runs.length), "runs"),
      kpiCard(rate, "finished OK"),
      kpiCard(secs.length && typeof fmtDuration === "function" ? fmtDuration(avg) : "—", "average time"),
      kpiCard(typeof fmtTokenCount === "function" ? fmtTokenCount(tokens) : String(tokens), "tokens used"),
      kpiCard(String(live), "running now", live > 0));
    chat.insertBefore(box, chat.firstChild);
  }

  if (typeof window.renderDashboard === "function") {
    const original = window.renderDashboard;
    window.renderDashboard = function (runs) {
      const r = original.apply(this, arguments);
      try { addKpis(runs); } catch (e) { /* the table is still there */ }
      return r;
    };
  }

  // ---- live-run chip in the top bar -----------------------------------
  function tickLive() {
    const chip = $id("livechip");
    if (!chip) return;
    let busy = false;
    try { busy = typeof runBusy !== "undefined" && runBusy; } catch (e) { busy = false; }
    if (!busy) { chip.hidden = true; return; }
    let secs = 0, agents = 0;
    try {
      secs = Math.round((Date.now() - runStart) / 1000);
      agents = new Set(runEvents.filter((e) => e.agent).map((e) => e.agent)).size;
    } catch (e) { /* keep zeros */ }
    $id("livechip-text").textContent = `Working · ${secs}s` + (agents ? ` · ${agents} agent${agents === 1 ? "" : "s"}` : "");
    chip.hidden = false;
  }
  setInterval(tickLive, 1000);

  // ---- rail pin + chat/team switch ------------------------------------
  const brand = $id("rail-brand");
  function setPinned(on) {
    document.body.classList.toggle("rail-pinned", on);
    try { savePref("railPinned", on); } catch (e) { /* storage unavailable */ }
    setTimeout(moveIndicator, 240);
  }
  try { if (prefs().railPinned) setPinned(true); } catch (e) { /* no prefs yet */ }
  if (brand) brand.onclick = () => setPinned(!document.body.classList.contains("rail-pinned"));

  function syncPaneButtons() {
    const main = document.querySelector("main");
    const cur = (main && main.dataset.pane) || "chat";
    document.querySelectorAll("#paneswitch button").forEach((b) =>
      b.setAttribute("aria-selected", String(b.dataset.pane === cur)));
  }
  document.querySelectorAll("#paneswitch button").forEach((b) => {
    b.onclick = () => {
      const main = document.querySelector("main");
      if (main) main.dataset.pane = b.dataset.pane;
      syncPaneButtons();
    };
  });
  // the old "tap the header to collapse" rule would hide the trace on phones
  const rh = $id("right-head");
  if (rh) rh.addEventListener("click", (e) => {
    if (e.target.closest && e.target.closest("#viewseg, #map-full")) return;
    if (matchMedia("(max-width: 1023px)").matches) e.stopImmediatePropagation();
  }, true);
  window.addEventListener("resize", moveIndicator);

  // ---- command palette --------------------------------------------------
  const pal = $id("palette"), q = $id("pal-q"), list = $id("pal-list");
  let items = [], shown = [], sel = 0, opener = null;

  const ICON = (d) => `<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${d}</svg>`;
  const I = {
    go: ICON('<path d="M5 12h14M13 6l6 6-6 6"/>'),
    gear: ICON('<path d="M4 7h10M18 7h2M4 17h2M10 17h10"/><circle cx="16" cy="7" r="2"/><circle cx="8" cy="17" r="2"/>'),
    team: ICON('<circle cx="9" cy="8" r="3"/><path d="M3 20c0-3.3 2.7-6 6-6s6 2.7 6 6M17 11a3 3 0 1 0 0-6M21 20c0-2.5-1.5-4.6-3.6-5.5"/>'),
    spark: ICON('<path d="M12 3l1.8 4.6L18.5 9l-4.7 1.4L12 15l-1.8-4.6L5.5 9l4.7-1.4z"/>'),
    moon: ICON('<path d="M20 14.5A8 8 0 1 1 9.5 4a6.5 6.5 0 0 0 10.5 10.5z"/>'),
    key: ICON('<rect x="3" y="6" width="18" height="12" rx="2"/><path d="M7 10h.01M11 10h.01M15 10h.01M7 14h10"/>'),
  };

  function goMode(m) {
    return () => { if (typeof setMode === "function") setMode(m); };
  }
  function openPane(btnId) {
    return () => {
      if (typeof activeTeam === "undefined" || !activeTeam) {
        if (typeof bubble === "function") bubble("system", "Pick or create a team first, then open its settings.");
        return;
      }
      if (typeof mode !== "undefined" && mode !== "run" && typeof setMode === "function") setMode("run");
      setTimeout(() => { const b = $id(btnId); if (b) b.click(); }, 60);
    };
  }

  function buildItems() {
    const out = [];
    const add = (group, label, icon, run, hint) => out.push({ group, label, icon, run, hint });
    add("Go to", "Build a team", I.go, goMode("build"), "1");
    add("Go to", "Run a team", I.go, goMode("run"), "2");
    add("Go to", "Dashboard", I.go, goMode("dashboard"), "3");
    const admin = $id("tab-admin");
    if (admin && admin.style.display !== "none") add("Go to", "Admin", I.go, goMode("admin"), "4");
    [["Schedule", "btn-schedule"], ["Webhook", "btn-webhook"], ["Approvals", "btn-approvals"],
     ["Tests", "btn-tests"], ["Connectors", "btn-connectors"], ["Knowledge", "btn-knowledge"],
     ["Limits", "btn-limits"], ["Memory", "btn-memory"]].forEach(([n, id]) => {
      if ($id(id)) add("Team settings", n, I.gear, openPane(id));
    });
    const sel = $id("teamsel");
    if (sel) Array.from(sel.options).forEach((o) => {
      add("Switch team", o.textContent, I.team, () => {
        if (typeof mode !== "undefined" && mode !== "run" && typeof setMode === "function") setMode("run");
        sel.value = o.value; sel.dispatchEvent(new Event("change", { bubbles: true }));
      });
    });
    const m = typeof mode !== "undefined" ? mode : "build";
    (STARTERS[m] || STARTERS.run).forEach((t) => add("Start with", t, I.spark, () => fillComposer(t)));
    add("Appearance", "Toggle light and dark", I.moon, () => {
      try { const next = currentTheme() === "dark" ? "light" : "dark"; applyTheme(next); savePref("theme", next); }
      catch (e) { /* theme helpers missing */ }
    });
    add("Help", "Keyboard shortcuts", I.key, () => { const k = $id("keys"); if (k) k.hidden = !k.hidden; }, "?");
    return out;
  }

  function score(item, terms) {
    const hay = (item.group + " " + item.label).toLowerCase();
    let s = 0;
    for (const t of terms) {
      const i = hay.indexOf(t);
      if (i < 0) return -1;
      s += i === 0 || hay[i - 1] === " " ? 2 : 1;
    }
    return s;
  }

  function render() {
    const terms = q.value.toLowerCase().split(/\s+/).filter(Boolean);
    shown = terms.length
      ? items.map((it) => [score(it, terms), it]).filter(([s]) => s >= 0).sort((a, b) => b[0] - a[0]).map(([, it]) => it)
      : items.slice();
    shown = shown.slice(0, 40);
    if (sel >= shown.length) sel = Math.max(0, shown.length - 1);
    list.textContent = "";
    if (!shown.length) {
      const e = document.createElement("div");
      e.className = "pal-empty"; e.textContent = "Nothing matches. Try a team name, a setting, or Build / Run.";
      list.appendChild(e);
      q.removeAttribute("aria-activedescendant");
      return;
    }
    let last = "";
    shown.forEach((it, i) => {
      if (!terms.length && it.group !== last) {
        const g = document.createElement("div");
        g.className = "pal-group"; g.textContent = it.group; last = it.group;
        g.setAttribute("role", "presentation");
        list.appendChild(g);
      }
      const row = document.createElement("div");
      row.className = "pal-item"; row.id = "pal-i" + i; row.setAttribute("role", "option");
      row.setAttribute("aria-selected", String(i === sel));
      row.insertAdjacentHTML("afterbegin", it.icon);
      const t = document.createElement("span"); t.textContent = it.label; row.appendChild(t);
      if (terms.length) { const h = document.createElement("span"); h.className = "hint"; h.textContent = it.group; row.appendChild(h); }
      else if (it.hint) { const k = document.createElement("kbd"); k.className = "hint"; k.textContent = it.hint; row.appendChild(k); }
      row.onmousemove = () => { if (sel !== i) { sel = i; mark(); } };
      row.onclick = () => run(i);
      list.appendChild(row);
    });
    q.setAttribute("aria-activedescendant", "pal-i" + sel);
  }

  function mark() {
    list.querySelectorAll(".pal-item").forEach((r, i) => r.setAttribute("aria-selected", String(i === sel)));
    q.setAttribute("aria-activedescendant", "pal-i" + sel);
    const cur = $id("pal-i" + sel);
    if (cur) cur.scrollIntoView({ block: "nearest" });
  }

  function openPalette() {
    if (!pal || !pal.hidden) return;
    opener = document.activeElement;
    items = buildItems(); sel = 0; q.value = "";
    pal.hidden = false;
    render();
    requestAnimationFrame(() => pal.classList.add("in"));
    q.focus();
  }

  function closePalette(restore = true) {
    if (!pal || pal.hidden) return;
    pal.classList.remove("in");
    pal.hidden = true;
    if (restore && opener && opener.focus) opener.focus();
  }

  function run(i) {
    const it = shown[i];
    if (!it) return;
    closePalette(false);
    setTimeout(() => it.run(), 30);
  }

  if (pal) {
    q.addEventListener("input", () => { sel = 0; render(); });
    q.addEventListener("keydown", (e) => {
      if (e.key === "ArrowDown") { e.preventDefault(); sel = Math.min(shown.length - 1, sel + 1); mark(); }
      else if (e.key === "ArrowUp") { e.preventDefault(); sel = Math.max(0, sel - 1); mark(); }
      else if (e.key === "Enter") { e.preventDefault(); run(sel); }
      else if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); closePalette(); }
      else if (e.key === "Tab") { e.preventDefault(); }
    });
    pal.addEventListener("mousedown", (e) => { if (e.target === pal) closePalette(); });
  }
  const open = $id("open-palette");
  if (open) open.onclick = openPalette;

  // ---- keyboard ---------------------------------------------------------
  let gPending = 0;
  const typing = (el) => el && (/^(INPUT|TEXTAREA|SELECT)$/.test(el.tagName) || el.isContentEditable);
  document.addEventListener("keydown", (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
      e.preventDefault(); e.stopImmediatePropagation();
      if (pal && !pal.hidden) closePalette(); else openPalette();
      return;
    }
    if (pal && !pal.hidden) return;
    if (e.key === "Escape") {
      const dr = $id("drawer");
      if (dr && dr.classList.contains("open")) {
        e.preventDefault();
        const x = $id("drawer-close"); if (x) x.click();
      }
      return;
    }
    if (typing(document.activeElement) || e.ctrlKey || e.metaKey || e.altKey) return;
    if (e.key === "/") { e.preventDefault(); const b = $id("input"); if (b) b.focus(); return; }
    if (Date.now() - gPending < 1200) {
      const m = { b: "build", r: "run", d: "dashboard" }[e.key];
      gPending = 0;
      if (m && typeof setMode === "function") { e.preventDefault(); setMode(m); }
      return;
    }
    if (e.key === "g") gPending = Date.now();
  }, true);

  // ---- first paint --------------------------------------------------------
  watchChat();
  moveIndicator();
  paneLabel();
  const t0 = $id("page-title");
  if (t0) t0.textContent = TITLES[typeof mode !== "undefined" ? mode : "build"] || "";
  addHero();
  settle();
  setTimeout(moveIndicator, 300);
  if (document.fonts && document.fonts.ready) document.fonts.ready.then(moveIndicator);
})();
