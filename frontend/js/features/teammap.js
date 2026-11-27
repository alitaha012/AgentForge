// Team map: the team as a graph. The supervisor sits on top, each manager
// leads the agents under it, and arrows show who hands work to whom. While a
// run is going the arrows and cards light up from the same events the trace
// shows: handed over, thinking, tool used, answered, failed, retried, and
// which model each agent was given. Clicking a card picks that agent, as the
// crew strip does. Wide panes draw a tree; narrow ones draw an indented list.

const mapEsc = (s) => esc(s).replace(/"/g, "&quot;");
const MAP = { state: {}, spec: null, view: "list", full: false, drawn: null };
const MAP_WIDE = { w: 208, h: 96, gx: 24, gy: 56 };
const MAP_LIST = { h: 80, gap: 12, indent: 24, pad: 8 };
const MAP_WORDS = { idle: "", working: "working", done: "done", failed: "failed",
                    blocked: "blocked", stopped: "stopped" };

// ---- the shape of the team -------------------------------------------------

function mapModel(spec) {
  if (!spec || !spec.main_agent) return null;
  const root = spec.main_agent.name;
  const subs = (spec.sub_agents || []).filter(a => a && a.name && a.name !== root);
  const by = new Map(subs.map(a => [a.name, a]));
  const boss = new Map();
  subs.forEach(a => (a.manages || []).forEach(n => {
    if (by.has(n) && n !== a.name && !boss.has(n)) boss.set(n, a.name);
  }));
  const kids = new Map([[root, []]]);
  subs.forEach(a => kids.set(a.name, []));
  subs.forEach(a => { if (!boss.has(a.name)) kids.get(root).push(a.name); });
  boss.forEach((b, n) => kids.get(b).push(n));

  const level = new Map([[root, 0]]), parent = new Map(), order = [root];
  const walk = (n) => {
    for (const c of kids.get(n)) {
      if (level.has(c)) continue;
      level.set(c, level.get(n) + 1); parent.set(c, n); order.push(c);
      walk(c);
    }
  };
  walk(root);
  // Agents that only manage each other in a loop are not under anyone; hang
  // them from the supervisor rather than lose them.
  subs.forEach(a => {
    if (!level.has(a.name)) {
      level.set(a.name, 1); parent.set(a.name, root); order.push(a.name); walk(a.name);
    }
  });

  const childrenOf = (n) => order.filter(c => parent.get(c) === n);
  const nodes = order.map(n => {
    const a = n === root ? spec.main_agent : by.get(n);
    return {
      name: n, level: level.get(n), parent: parent.get(n) || null,
      role: (n === root ? a.goal : a.role) || "", nickname: a.nickname || "",
      dept: n === root ? "" : (a.department || ""), lead: childrenOf(n).length > 0,
      off: n !== root && a.active === false,
      toolsets: (a.toolsets || []).concat(a.skills || []),
    };
  });
  const edges = nodes.filter(n => n.parent).map(n => ({ from: n.parent, to: n.name }));
  const depts = [...new Set(nodes.map(n => n.dept).filter(Boolean))];
  return { root, nodes, edges, depts, childrenOf };
}

function mapHue(text) { return FIG_HUES[hash32(text) % FIG_HUES.length]; }

// Positions for every card and a path for every arrow. `width` is the room
// the pane has; a tree is used only when it fits in it.
function mapLayout(model, width) {
  const W = MAP_WIDE, L = MAP_LIST;
  const leaves = model.nodes.filter(n => !model.childrenOf(n.name).length).length;
  const treeW = leaves * (W.w + W.gx) - W.gx;
  const wide = treeW <= width && model.nodes.length > 1;
  const pos = {};
  if (wide) {
    let slot = 0;
    const place = (n) => {
      const ks = model.childrenOf(n);
      if (!ks.length) { pos[n] = { x: slot++ * (W.w + W.gx), w: W.w }; }
      else {
        ks.forEach(place);
        const a = pos[ks[0]].x, b = pos[ks[ks.length - 1]].x;
        pos[n] = { x: (a + b) / 2, w: W.w };
      }
    };
    place(model.root);
    const lvl = new Map(model.nodes.map(n => [n.name, n.level]));
    Object.keys(pos).forEach(n => { pos[n].y = lvl.get(n) * (W.h + W.gy); pos[n].h = W.h; });
    const maxLevel = Math.max(...model.nodes.map(n => n.level));
    var height = (maxLevel + 1) * (W.h + W.gy) - W.gy, total = treeW;
  } else {
    const inner = Math.max(width, 240);
    model.nodes.forEach((n, i) => {
      const x = n.level * L.indent;
      pos[n.name] = { x, y: i * (L.h + L.gap), w: Math.max(inner - x, 200), h: L.h };
    });
    var height = model.nodes.length * (L.h + L.gap) - L.gap;
    total = Math.max(...Object.values(pos).map(p => p.x + p.w));
  }
  const paths = model.edges.map(e => {
    const a = pos[e.from], b = pos[e.to];
    let d;
    if (wide) {
      const x1 = a.x + a.w / 2, y1 = a.y + a.h, x2 = b.x + b.w / 2, y2 = b.y, m = (y1 + y2) / 2;
      d = `M${x1} ${y1} C${x1} ${m} ${x2} ${m} ${x2} ${y2}`;
    } else {
      const x1 = a.x + 16, y1 = a.y + a.h, y2 = b.y + b.h / 2;
      d = `M${x1} ${y1} V${y2 - 8} Q${x1} ${y2} ${x1 + 8} ${y2} H${b.x}`;
    }
    return { ...e, d };
  });
  return { wide, pos, paths, width: total, height };
}

// ---- what the run is doing -------------------------------------------------

function mapNode(name) {
  return MAP.state[name] || (MAP.state[name] = { s: "idle", note: "", model: "", calls: 0, t0: 0, t1: 0 });
}

function mapSet(name, s) {
  if (!name) return;
  const n = mapNode(name);
  if (s === "working" && n.s !== "working") { n.t0 = Date.now(); n.t1 = 0; }
  if (["done", "failed", "stopped", "blocked"].includes(s) && n.s === "working") n.t1 = Date.now();
  n.s = s;
}

function mapShort(text) {
  const t = String(text || "").split("\n")[0].trim();
  return t.length > 90 ? t.slice(0, 87).trimEnd() + "…" : t;
}

function mapReset() {
  MAP.state = {};
  mapPaint();
}

function mapEvent(ev, quiet) {
  if (!ev || !ev.kind) return;
  const a = ev.agent;
  switch (ev.kind) {
    case "delegate":
      mapSet(a, "working"); mapSet(ev.to, "working");
      if (a) mapNode(a).note = "→ " + (ev.to || "");
      if (ev.to) mapNode(ev.to).note = mapShort(ev.text);
      if (!quiet) mapPacket(a, ev.to);
      if (!quiet && typeof officeHandoff === "function") officeHandoff(a, ev.to);
      break;
    case "manages": case "thinking": mapSet(a, "working"); break;
    case "tool_call": if (a) { mapSet(a, "working"); const n = mapNode(a); n.calls++; n.note = mapShort(ev.text); } break;
    case "agent_result": mapSet(a, "done"); if (a) mapNode(a).note = mapShort(ev.text); break;
    case "final":
      Object.keys(MAP.state).forEach(k => { if (MAP.state[k].s === "working") mapSet(k, "done"); });
      mapSet(a, "done"); if (a) mapNode(a).note = mapShort(ev.text);
      break;
    case "error": if (a) { mapSet(a, "failed"); mapNode(a).note = mapShort(ev.text); } break;
    case "blocked": if (a) { mapSet(a, "blocked"); mapNode(a).note = mapShort(ev.text); } break;
    case "retry": case "fallback": if (a) mapNode(a).note = mapShort(ev.text); break;
    case "cancelled":
      Object.keys(MAP.state).forEach(k => { if (MAP.state[k].s === "working") mapSet(k, "stopped"); });
      break;
    case "model_chosen": {
      const m = /^(\S+)/.exec(ev.text || "");
      if (a && m) mapNode(a).model = m[1].split("/").pop();
      break;
    }
    default: return;
  }
  mapPaint();
}

function mapReplay(events) {
  MAP.state = {};
  (events || []).forEach(e => mapEvent(e, true));
  mapPaint();
}

// ---- drawing -----------------------------------------------------------------

function mapSeconds(n) {
  if (!n.t0 || !n.t1) return "";
  const s = Math.max(1, Math.round((n.t1 - n.t0) / 1000));
  return s + "s";
}

function mapCard(n, p) {
  const hue = n.dept ? `hsl(${mapHue(n.dept)} 45% 42%)` : "var(--rule-strong)";
  const label = n.nickname || n.name;
  return `<button type="button" class="mnode${n.lead ? " lead" : ""}${n.off ? " off" : ""}"
      data-agent="${mapEsc(n.name)}"
      style="left:${p.x}px;top:${p.y}px;width:${p.w}px;height:${p.h}px;--dept:${hue}">
    <span class="mfig">${figure(n.name, { lead: n.lead, size: 32 })}</span>
    <span class="mhead"><span class="mname">${mapEsc(label)}</span>
      <span class="mrole">${mapEsc(n.role)}</span></span>
    <span class="mstat"><i class="mdot"></i><span class="mword"></span>
      <span class="mmodel" hidden></span><span class="mcalls" hidden></span></span>
    <span class="mnote" hidden></span>
  </button>`;
}

function renderMap(spec) {
  if (spec !== undefined) MAP.spec = spec;
  if (MAP.view === "office" && typeof officeRender === "function") officeRender();
  const box = document.getElementById("teammap");
  if (!box) return;
  const model = mapModel(MAP.spec);
  if (!model) {
    box.innerHTML = `<div class="empty">No team yet. Describe the work in Build and the team appears here.</div>`;
    MAP.drawn = null;
    return;
  }
  const room = Math.max(box.clientWidth - 2 * 16, 0) || 480;
  const lay = mapLayout(model, room);
  const off = lay.wide ? Math.max(0, (room - lay.width) / 2) : 0;
  const key = JSON.stringify([model.nodes.map(n => [n.name, n.parent, n.dept, n.off, n.role, n.nickname]), lay.wide, Math.round(lay.width)]);
  MAP.drawn = { model, lay, off };
  const legend = model.depts.length
    ? `<div class="mlegend">${model.depts.map(d =>
        `<span><i style="background:hsl(${mapHue(d)} 45% 42%)"></i>${mapEsc(d)}</span>`).join("")}</div>` : "";
  const close = MAP.full ? `<button type="button" class="ghost mclose" id="map-close">Close</button>` : "";
  box.innerHTML = `${close}<div class="mcanvas" style="width:${Math.max(lay.width + off, 0)}px;height:${lay.height}px">
      <svg class="medges" width="${lay.width + off}" height="${lay.height}" aria-hidden="true">
        ${lay.paths.map(e => `<path class="medge" data-from="${mapEsc(e.from)}" data-to="${mapEsc(e.to)}"
            transform="translate(${off} 0)" d="${e.d}"/>`).join("")}
      </svg>
      <div class="mlayer" style="left:${off}px">${model.nodes.map(n => mapCard(n, lay.pos[n.name])).join("")}</div>
    </div>${legend}
    <p class="mhint">Click an agent to see only its steps.</p>`;
  box.dataset.layout = lay.wide ? "tree" : "list";
  const cb = box.querySelector("#map-close");
  if (cb) cb.onclick = () => setMapFull(false);
  box.dataset.key = key;
  box.querySelectorAll(".mnode").forEach(b => {
    b.onclick = () => {
      if (typeof pickAgent === "function") pickAgent(b.dataset.agent);
      setMapView("list");
    };
  });
  mapPaint();
}

function mapPaint() {
  if (typeof officeTouch === "function") officeTouch();
  const box = document.getElementById("teammap");
  if (!box || !MAP.drawn) return;
  box.querySelectorAll(".mnode").forEach(b => {
    const name = b.dataset.agent, n = MAP.state[name] || { s: "idle", note: "", model: "", calls: 0 };
    const off = b.classList.contains("off");
    for (const c of ["idle", "working", "done", "failed", "blocked", "stopped"]) b.classList.toggle(c, n.s === c);
    b.classList.toggle("picked", typeof picked !== "undefined" && picked === name);
    const word = off ? "off" : (MAP_WORDS[n.s] || "");
    const secs = n.s === "done" ? mapSeconds(n) : "";
    b.querySelector(".mword").textContent = word + (secs ? " · " + secs : "");
    const m = b.querySelector(".mmodel"); m.textContent = n.model; m.hidden = !n.model;
    const c = b.querySelector(".mcalls"); c.textContent = n.calls ? `${n.calls} tool${n.calls > 1 ? "s" : ""}` : ""; c.hidden = !n.calls;
    const t = b.querySelector(".mnote"); t.textContent = n.note; t.hidden = !n.note;
    const label = b.querySelector(".mname").textContent;
    b.setAttribute("aria-label", `${label}${word ? ", " + word : ""}${n.note ? ". " + n.note : ""}`);
  });
  box.querySelectorAll(".medge").forEach(p => {
    const child = (MAP.state[p.dataset.to] || {}).s || "idle";
    for (const c of ["live", "ok", "bad"]) p.classList.remove(c);
    if (child === "working") p.classList.add("live");
    else if (child === "done") p.classList.add("ok");
    else if (["failed", "blocked"].includes(child)) p.classList.add("bad");
  });
}

// A dot that travels from the one who handed work over to the one who got it.
function mapPacket(from, to) {
  const box = document.getElementById("teammap");
  if (!box || !MAP.drawn || !from || !to || MAP.view !== "map") return;
  if (window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  const path = [...box.querySelectorAll(".medge")].find(p => p.dataset.from === from && p.dataset.to === to);
  const canvas = box.querySelector(".mcanvas");
  if (!path || !canvas) return;
  const dot = document.createElement("i");
  dot.className = "mpacket";
  dot.style.offsetPath = `path("${path.getAttribute("d")}")`;
  dot.style.marginLeft = MAP.drawn.off + "px";
  dot.addEventListener("animationend", () => dot.remove());
  canvas.appendChild(dot);
}

// ---- switching between the list and the map ----------------------------------

function setMapView(v) {
  MAP.view = v === "map" || v === "office" ? v : "list";
  const pane = document.getElementById("right-pane");
  if (pane) pane.classList.toggle("mapview", MAP.view !== "list");
  const map = document.getElementById("teammap");
  if (map) map.hidden = MAP.view !== "map";
  const office = document.getElementById("office3d");
  if (office) office.hidden = MAP.view !== "office";
  if (MAP.view !== "office" && typeof officeHide === "function") officeHide();
  for (const [id, on] of [["view-list", MAP.view === "list"], ["view-map", MAP.view === "map"], ["view-office", MAP.view === "office"]]) {
    const b = document.getElementById(id);
    if (b) { b.setAttribute("aria-selected", String(on)); b.classList.toggle("on", on); }
  }
  const full = document.getElementById("map-full");
  if (full) full.hidden = MAP.view === "list";
  if (MAP.view === "list") setMapFull(false);
  if (MAP.view === "map") renderMap();
  if (MAP.view === "office" && typeof officeShow === "function") officeShow();
}

function setMapFull(on) {
  MAP.full = !!on;
  const map = document.getElementById("teammap");
  if (map) map.classList.toggle("full", MAP.full);
  const office = document.getElementById("office3d");
  if (office) office.classList.toggle("full", MAP.full);
  const b = document.getElementById("map-full");
  if (b) { b.textContent = MAP.full ? "Close" : "Expand"; b.setAttribute("aria-pressed", String(MAP.full)); }
  if (MAP.view === "map") renderMap();
  if (MAP.view === "office" && typeof officeShow === "function") officeShow();
}

// Called by the mode switch: the dashboard and admin show their own things on
// the right, so the map is only offered where a team is on screen.
function syncMapView() {
  const seg = document.getElementById("viewseg");
  const here = typeof mode !== "undefined" && (mode === "build" || mode === "run");
  if (seg) seg.hidden = !here;
  if (!here && MAP.view !== "list") setMapView("list");
}

function initTeamMap() {
  const l = document.getElementById("view-list"), m = document.getElementById("view-map");
  if (!l || !m || m.dataset.ready) return;
  m.dataset.ready = "1";
  l.onclick = () => setMapView("list");
  m.onclick = () => setMapView("map");
  const o = document.getElementById("view-office");
  if (o) o.onclick = () => setMapView("office");
  const full = document.getElementById("map-full");
  if (full) full.onclick = () => setMapFull(!MAP.full);
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && MAP.full) { e.stopPropagation(); setMapFull(false); }
  }, true);
  const box = document.getElementById("teammap");
  if (box && window.ResizeObserver) {
    let last = 0;
    new ResizeObserver(() => {
      const w = box.clientWidth;
      if (MAP.view === "map" && Math.abs(w - last) > 8) { last = w; renderMap(); }
    }).observe(box);
  }
  syncMapView();
}

if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", initTeamMap);
else initTeamMap();
