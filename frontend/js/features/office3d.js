// 3D office: the team as a room. The supervisor has the desk at the back, the
// other agents sit at desks in front of it, grouped by department (each
// department has its own rug). A desk lights up from the same run state the
// Map uses (MAP.state): the screen glows and the agent bobs while working,
// goes green when done and red on failure, and a small orb flies from one desk
// to another when work is handed over. Drag to turn the room, scroll or pinch
// to zoom, click an agent to see only its steps.
//
// three.js is loaded the first time the 3D view is opened, from our own
// server (frontend/vendor/three), never from a CDN. It is a tree-shaken build
// of r187 with only the classes used here:
//   Scene PerspectiveCamera WebGLRenderer Group Mesh Color Vector3 Raycaster
//   Vector2 BoxGeometry CylinderGeometry SphereGeometry PlaneGeometry
//   RingGeometry CapsuleGeometry MeshStandardMaterial MeshBasicMaterial
//   SpriteMaterial Sprite CanvasTexture HemisphereLight DirectionalLight
//   AmbientLight SRGBColorSpace DoubleSide MathUtils
// Where WebGL is missing it says so and the Map view still works.

const OFFICE_SRC = "/static/vendor/three/three.office.min.js";
const OFFICE = { T: null, loading: null, run: null };
const OFFICE_GX = 4.2, OFFICE_GZ = 4.4;

// ---- where everyone sits (pure, no graphics) --------------------------------

function officeLayout(model) {
  const root = model.nodes.find(n => n.level === 0) || model.nodes[0];
  const rest = model.nodes.filter(n => n !== root);
  const depts = [...new Set(rest.map(n => n.dept || ""))];
  // Teammates of one department sit together; otherwise the team's own order.
  rest.sort((a, b) => depts.indexOf(a.dept || "") - depts.indexOf(b.dept || "") || a.level - b.level);
  const cols = Math.min(4, Math.max(1, Math.ceil(Math.sqrt(rest.length))));
  const rows = Math.ceil(rest.length / cols);
  const desks = [{ name: root.name, node: root, x: 0, z: 0, root: true }];
  rest.forEach((n, i) => {
    const r = Math.floor(i / cols), c = i % cols;
    const inRow = Math.min(cols, rest.length - r * cols);
    desks.push({ name: n.name, node: n, x: (c - (inRow - 1) / 2) * OFFICE_GX, z: (r + 1) * OFFICE_GZ + 0.6, root: false });
  });
  const width = Math.max(cols - 1, 0) * OFFICE_GX + 6;
  const depth = (rest.length ? rows * OFFICE_GZ + 0.6 : 0) + 6;
  return { desks, width, depth, centerZ: (depth - 6) / 2, cols, rows };
}

// ---- loading three.js --------------------------------------------------------

function officeLoad() {
  if (OFFICE.T) return Promise.resolve(OFFICE.T);
  if (!OFFICE.loading) {
    OFFICE.loading = import(OFFICE_SRC).then(m => (OFFICE.T = m)).catch(e => { OFFICE.loading = null; throw e; });
  }
  return OFFICE.loading;
}

// ---- showing and hiding ------------------------------------------------------

function officeHost() { return document.getElementById("office3d"); }

function officeNote(host, text, withMap) {
  host.innerHTML = "";
  const p = document.createElement("div");
  p.className = "office-note";
  p.textContent = text;
  if (withMap) {
    const b = document.createElement("button");
    b.type = "button"; b.className = "ghost"; b.textContent = "Show the map";
    b.onclick = () => setMapView("map");
    p.append(b);
  }
  host.append(p);
}

async function officeShow() {
  const host = officeHost();
  if (!host) return;
  officeHide();
  const model = typeof mapModel === "function" ? mapModel(MAP.spec) : null;
  if (!model) { officeNote(host, "No team yet. Describe the work in Build and the office appears here.", false); return; }
  officeNote(host, "Setting up the office…", false);
  let T;
  try { T = await officeLoad(); }
  catch (e) { if (MAP.view === "office") officeNote(host, "The 3D library could not be loaded. The Map view shows the same team.", true); return; }
  if (MAP.view !== "office") return;           // closed while loading
  host.innerHTML = "";
  const run = officeBuild(T, host, model);
  if (!run) { officeNote(host, "This browser cannot draw 3D here. The Map view shows the same team.", true); return; }
  OFFICE.run = run;
}

function officeHide() {
  if (OFFICE.run) { OFFICE.run.dispose(); OFFICE.run = null; }
}

// Called when the team changes or the theme flips while the office is open.
function officeRender() {
  if (typeof MAP !== "undefined" && MAP.view === "office") officeShow();
}

// Something in the run changed: draw the next frame.
function officeTouch() { if (OFFICE.run) OFFICE.run.dirty = true; }

// Work handed from one agent to another: fly an orb between their desks.
function officeHandoff(from, to) { if (OFFICE.run) OFFICE.run.handoff(from, to); }

// ---- building the room -------------------------------------------------------

function officeCss(name, fallback) {
  const v = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  return v || fallback;
}

function officeBuild(T, host, model) {
  const lay = officeLayout(model);
  const canvas = document.createElement("canvas");
  canvas.className = "office-canvas";
  canvas.tabIndex = 0;
  canvas.setAttribute("role", "img");
  canvas.setAttribute("aria-label", "3D office. Use the list of agents below, or the arrow keys to turn the room.");
  let renderer;
  try {
    renderer = new T.WebGLRenderer({ canvas, antialias: true, alpha: true, powerPreference: "low-power" });
  } catch (e) { return null; }
  host.append(canvas);
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
  renderer.outputColorSpace = T.SRGBColorSpace;

  const dark = (document.documentElement.dataset.theme || (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light")) === "dark";
  const col = (n, f) => new T.Color(officeCss(n, f));
  const C = {
    floor: col("--sunk", dark ? "#141210" : "#F0EBE2"),
    wood: col("--rule-strong", dark ? "#473F37" : "#D6CCBD"),
    ink: col("--ink", dark ? "#F0EBE3" : "#241F1A"),
    chair: col("--muted", dark ? "#9A8F82" : "#7B7065"),
    idle: col("--quiet", "#A89D90"), work: col("--ember-fill", "#D9822B"),
    done: col("--running", dark ? "#7FB88F" : "#4E7A5E"), bad: col("--fault", dark ? "#DE8784" : "#A8484A"),
    wait: col("--pending", dark ? "#D6A75C" : "#A9772B"),
  };
  const STATE_COLOR = { idle: C.idle, working: C.work, done: C.done, failed: C.bad, blocked: C.wait, stopped: C.idle };
  const reduced = !!(window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches);

  const scene = new T.Scene();
  const cam = new T.PerspectiveCamera(40, 1, 0.1, 200);
  scene.add(new T.HemisphereLight(0xffffff, C.floor, dark ? 1.1 : 1.35));
  const sun = new T.DirectionalLight(0xffffff, dark ? 1.0 : 1.5);
  sun.position.set(6, 12, 8);
  scene.add(sun);

  const std = (color, o = {}) => new T.MeshStandardMaterial({ color, roughness: 0.85, metalness: 0, ...o });
  const floorMat = std(C.floor), woodMat = std(C.wood), chairMat = std(C.chair), inkMat = std(C.ink);
  const skinMat = std(0xe3bf9f);
  const geo = {
    floor: new T.PlaneGeometry(lay.width + 8, lay.depth + 8),
    top: new T.BoxGeometry(2.6, 0.12, 1.3), leg: new T.BoxGeometry(0.12, 0.78, 1.1),
    frame: new T.BoxGeometry(1.1, 0.7, 0.06), stand: new T.BoxGeometry(0.12, 0.3, 0.12),
    screen: new T.PlaneGeometry(1.0, 0.6), keys: new T.BoxGeometry(0.7, 0.04, 0.25),
    seat: new T.CylinderGeometry(0.45, 0.45, 0.1, 16), back: new T.BoxGeometry(0.8, 0.8, 0.1),
    body: new T.CapsuleGeometry(0.28, 0.5, 4, 10), head: new T.SphereGeometry(0.26, 16, 12),
    rug: new T.PlaneGeometry(3.6, 3.6), ring: new T.RingGeometry(1.7, 1.85, 40), orb: new T.SphereGeometry(0.16, 12, 10),
  };
  const mats = [floorMat, woodMat, chairMat, inkMat, skinMat];
  const textures = [];
  const bodyMats = new Map();

  const floor = new T.Mesh(geo.floor, floorMat);
  floor.rotation.x = -Math.PI / 2;
  floor.position.set(0, 0, lay.centerZ);
  scene.add(floor);

  const hueOf = (t) => (typeof mapHue === "function" ? mapHue(t) : 200);
  const pickables = [];
  const desks = new Map();

  function label(d) {
    const c = document.createElement("canvas");
    c.width = 512; c.height = 128;
    const tex = new T.CanvasTexture(c);
    tex.colorSpace = T.SRGBColorSpace;
    textures.push(tex);
    const mat = new T.SpriteMaterial({ map: tex, transparent: true, depthTest: false });
    mats.push(mat);
    const sp = new T.Sprite(mat);
    sp.scale.set(3.4, 0.85, 1);
    sp.position.set(0, d.root ? 3.55 : 3.0, -0.95);
    sp.renderOrder = 10;
    d.paintLabel = (name, line, on) => {
      const g = c.getContext("2d");
      g.clearRect(0, 0, 512, 128);
      g.fillStyle = dark ? "rgba(34,30,26,.92)" : "rgba(255,253,250,.94)";
      g.strokeStyle = on ? "#" + C.work.getHexString() : (dark ? "#473F37" : "#D6CCBD");
      g.lineWidth = on ? 6 : 3;
      g.beginPath(); g.roundRect(6, 6, 500, 116, 22); g.fill(); g.stroke();
      g.fillStyle = "#" + C.ink.getHexString();
      g.font = "600 40px system-ui, sans-serif";
      g.textBaseline = "middle";
      g.fillText(name.length > 22 ? name.slice(0, 21) + "…" : name, 28, 44);
      g.fillStyle = "#" + C.chair.getHexString();
      g.font = "400 30px system-ui, sans-serif";
      g.fillText(line.length > 30 ? line.slice(0, 29) + "…" : line, 28, 92);
      tex.needsUpdate = true;
    };
    return sp;
  }

  lay.desks.forEach(dk => {
    const n = dk.node, g = new T.Group();
    g.position.set(dk.x, 0, dk.z);
    if (dk.root) g.scale.setScalar(1.2);
    const add = (geom, mat, x, y, z) => { const m = new T.Mesh(geom, mat); m.position.set(x, y, z); m.userData.agent = n.name; g.add(m); pickables.push(m); return m; };
    if (n.dept) {
      const rugMat = std(new T.Color(`hsl(${hueOf(n.dept)}, 35%, ${dark ? 24 : 78}%)`));
      mats.push(rugMat);
      const rug = new T.Mesh(geo.rug, rugMat);
      rug.rotation.x = -Math.PI / 2; rug.position.set(0, 0.01, -0.3);
      g.add(rug);
    }
    add(geo.top, woodMat, 0, 0.78, 0);
    add(geo.leg, woodMat, -1.15, 0.39, 0); add(geo.leg, woodMat, 1.15, 0.39, 0);
    add(geo.stand, inkMat, 0, 0.99, 0.15); add(geo.frame, inkMat, 0, 1.3, 0.15);
    add(geo.keys, inkMat, 0, 0.86, 0.35);
    const screenMat = new T.MeshStandardMaterial({ color: 0x151515, emissive: C.idle, emissiveIntensity: 0.12, roughness: 0.4 });
    mats.push(screenMat);
    const screen = add(geo.screen, screenMat, 0, 1.3, 0.19);
    add(geo.seat, chairMat, 0, 0.55, -0.95); add(geo.back, chairMat, 0, 1.0, -1.42);
    const hue = hueOf(n.name);
    const key = (dk.root ? "L" : "P") + hue;
    if (!bodyMats.has(key)) { const m = std(new T.Color(`hsl(${hue}, ${dk.root ? 12 : 36}%, ${dk.root ? 32 : 46}%)`)); bodyMats.set(key, m); mats.push(m); }
    const body = add(geo.body, bodyMats.get(key), 0, 1.05, -0.95);
    const head = add(geo.head, skinMat, 0, 1.78, -0.95);
    const ringMat = new T.MeshBasicMaterial({ color: C.idle, transparent: true, opacity: 0.85, side: T.DoubleSide });
    mats.push(ringMat);
    const ring = new T.Mesh(geo.ring, ringMat);
    ring.rotation.x = -Math.PI / 2; ring.position.set(0, 0.03, -0.3); ring.visible = false;
    g.add(ring);
    const d = { name: n.name, group: g, screenMat, ringMat, ring, body, head, state: "", shown: "", x: dk.x, z: dk.z, root: dk.root };
    const sp = label(d);
    g.add(sp);
    scene.add(g);
    desks.set(n.name, d);
  });

  // ---- the camera ----------------------------------------------------------
  const view = { az: 0.45, el: 0.72, zoom: 1 };
  const tgt = { x: 0, y: 0.8, z: lay.centerZ };
  function fit() {
    const w = Math.max(host.clientWidth, 160), h = Math.max(host.clientHeight, 160);
    renderer.setSize(w, h, false);
    cam.aspect = w / h; cam.updateProjectionMatrix();
    const vf = (cam.fov * Math.PI) / 180, hf = 2 * Math.atan(Math.tan(vf / 2) * cam.aspect);
    view.dist = (Math.hypot(lay.width, lay.depth) / 2 + 1) / Math.sin(Math.min(vf, hf) / 2) * 0.62;
    run.dirty = true;
  }
  function place() {
    const d = view.dist * view.zoom, ce = Math.cos(view.el);
    cam.position.set(tgt.x + d * Math.sin(view.az) * ce, tgt.y + d * Math.sin(view.el), tgt.z + d * Math.cos(view.az) * ce);
    cam.lookAt(tgt.x, tgt.y, tgt.z);
  }

  // ---- what each desk shows ---------------------------------------------------
  const word = (s) => (typeof MAP_WORDS !== "undefined" ? MAP_WORDS[s] : "") || "";
  function sync(now) {
    desks.forEach(d => {
      const st = (MAP.state && MAP.state[d.name]) || { s: "idle", note: "" };
      const on = typeof picked !== "undefined" && picked === d.name;
      const sig = st.s + "|" + (st.note || "") + "|" + on;
      if (sig === d.shown) return;
      d.shown = sig; d.state = st.s; run.dirty = true;
      const c = STATE_COLOR[st.s] || C.idle;
      d.screenMat.emissive.copy(c);
      d.screenMat.emissiveIntensity = st.s === "idle" ? 0.12 : 0.8;
      d.ringMat.color.copy(c);
      d.ring.visible = st.s !== "idle";
      d.ring.scale.setScalar(on ? 1.15 : 1);
      const node = (model.nodes.find(n => n.name === d.name) || {});
      d.paintLabel(node.nickname || d.name, st.note || word(st.s) || node.role || "", st.s === "working" || on);
      const li = list.querySelector(`[data-agent="${CSS.escape(d.name)}"]`);
      if (li) li.setAttribute("aria-label", `${node.nickname || d.name}${word(st.s) ? ", " + word(st.s) : ""}${st.note ? ". " + st.note : ""}`);
    });
  }

  // ---- the orbs that carry work between desks -------------------------------------
  const orbs = [];
  function handoff(from, to) {
    const a = desks.get(from), b = desks.get(to);
    if (!a || !b || reduced) return;
    const mat = new T.MeshBasicMaterial({ color: C.work });
    mats.push(mat);
    const mesh = new T.Mesh(geo.orb, mat);
    scene.add(mesh);
    orbs.push({ mesh, a, b, t0: performance.now() });
    run.dirty = true;
  }

  // ---- input ----------------------------------------------------------------------
  const ac = new AbortController();
  const sig = { signal: ac.signal };
  const ptrs = new Map();
  let moved = 0, downAt = 0, pinch = 0;
  const ray = new T.Raycaster(), v2 = new T.Vector2();
  function hit(e) {
    const r = canvas.getBoundingClientRect();
    v2.set(((e.clientX - r.left) / r.width) * 2 - 1, -((e.clientY - r.top) / r.height) * 2 + 1);
    ray.setFromCamera(v2, cam);
    const h = ray.intersectObjects(pickables, false)[0];
    return h ? h.object.userData.agent : null;
  }
  canvas.style.touchAction = "none";
  canvas.addEventListener("pointerdown", e => {
    canvas.setPointerCapture(e.pointerId);
    ptrs.set(e.pointerId, { x: e.clientX, y: e.clientY });
    moved = 0; downAt = performance.now();
    if (ptrs.size === 2) { const [p, q] = [...ptrs.values()]; pinch = Math.hypot(p.x - q.x, p.y - q.y); }
  }, sig);
  canvas.addEventListener("pointermove", e => {
    const p = ptrs.get(e.pointerId);
    if (!p) { canvas.style.cursor = hit(e) ? "pointer" : "grab"; return; }
    const dx = e.clientX - p.x, dy = e.clientY - p.y;
    p.x = e.clientX; p.y = e.clientY;
    moved += Math.abs(dx) + Math.abs(dy);
    if (ptrs.size === 2) {
      const [a, b] = [...ptrs.values()], dist = Math.hypot(a.x - b.x, a.y - b.y);
      if (pinch) view.zoom = Math.min(1.8, Math.max(0.45, view.zoom * (pinch / dist)));
      pinch = dist;
    } else {
      view.az = Math.min(1.3, Math.max(-1.3, view.az - dx * 0.008));
      view.el = Math.min(1.25, Math.max(0.3, view.el + dy * 0.006));
    }
    run.dirty = true;
  }, sig);
  const up = e => {
    const had = ptrs.delete(e.pointerId);
    if (ptrs.size < 2) pinch = 0;
    if (had && e.type === "pointerup" && moved < 6 && performance.now() - downAt < 500) {
      const name = hit(e);
      if (name) choose(name);
    }
  };
  canvas.addEventListener("pointerup", up, sig);
  canvas.addEventListener("pointercancel", up, sig);
  canvas.addEventListener("wheel", e => {
    e.preventDefault();
    view.zoom = Math.min(1.8, Math.max(0.45, view.zoom * Math.exp(e.deltaY * 0.001)));
    run.dirty = true;
  }, { passive: false, signal: ac.signal });
  canvas.addEventListener("keydown", e => {
    const k = { ArrowLeft: [-0.12, 0, 1], ArrowRight: [0.12, 0, 1], ArrowUp: [0, -0.08, 1], ArrowDown: [0, 0.08, 1] }[e.key];
    if (k) { view.az = Math.min(1.3, Math.max(-1.3, view.az + k[0])); view.el = Math.min(1.25, Math.max(0.3, view.el + k[1])); }
    else if (e.key === "+" || e.key === "=") view.zoom = Math.max(0.45, view.zoom * 0.9);
    else if (e.key === "-") view.zoom = Math.min(1.8, view.zoom * 1.1);
    else return;
    e.preventDefault(); run.dirty = true;
  }, sig);
  function choose(name) {
    if (typeof pickAgent === "function") pickAgent(name);
    setMapView("list");
  }

  // The same agents as a plain list, for keyboard and screen-reader users.
  const list = document.createElement("ul");
  list.className = "office-agents";
  lay.desks.forEach(dk => {
    const li = document.createElement("li"), b = document.createElement("button");
    b.type = "button"; b.dataset.agent = dk.name;
    b.textContent = dk.node.nickname || dk.name;
    b.onclick = () => choose(dk.name);
    li.append(b); list.append(li);
  });
  host.append(list);

  // ---- the loop ----------------------------------------------------------------------
  let raf = 0, alive = true;
  const run = {
    dirty: true, handoff,
    dispose() {
      alive = false; cancelAnimationFrame(raf); ac.abort(); ro.disconnect(); mo.disconnect();
      Object.values(geo).forEach(g => g.dispose());
      mats.forEach(m => m.dispose());
      textures.forEach(t => t.dispose());
      renderer.dispose();
      if (renderer.forceContextLoss) renderer.forceContextLoss();
      host.innerHTML = "";
    },
  };
  function frame(now) {
    if (!alive) return;
    raf = requestAnimationFrame(frame);
    if (document.hidden) return;
    sync(now);
    let moving = false;
    desks.forEach(d => {
      if (d.state === "working" && !reduced) {
        moving = true;
        d.head.position.y = 1.78 + Math.sin(now / 160) * 0.04;
        d.screenMat.emissiveIntensity = 0.65 + Math.sin(now / 220) * 0.2;
      } else if (d.state === "failed" && !reduced) {
        d.body.position.x = Math.sin(now / 45) * 0.02 * (now % 1200 < 600 ? 1 : 0);
        moving = moving || now % 1200 < 600;
      } else { d.head.position.y = 1.78; d.body.position.x = 0; }
    });
    for (let i = orbs.length - 1; i >= 0; i--) {
      const o = orbs[i], t = (performance.now() - o.t0) / 900;
      if (t >= 1) { scene.remove(o.mesh); o.mesh.material.dispose(); orbs.splice(i, 1); run.dirty = true; continue; }
      o.mesh.position.set(o.a.x + (o.b.x - o.a.x) * t, 2.4 + Math.sin(Math.PI * t) * 1.2, o.a.z + (o.b.z - o.a.z) * t);
      moving = true;
    }
    if (run.dirty || moving) { run.dirty = false; place(); renderer.render(scene, cam); }
  }
  const ro = new ResizeObserver(fit);
  ro.observe(host);
  // A theme change repaints the room in the new colours.
  const mo = new MutationObserver(() => officeRender());
  mo.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
  fit(); place();
  sync(0);
  raf = requestAnimationFrame(frame);
  return run;
}
