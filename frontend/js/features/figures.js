function hash32(s) {
  let x = 2166136261;
  for (let i = 0; i < s.length; i++) { x ^= s.charCodeAt(i); x = Math.imul(x, 16777619); }
  return x >>> 0;
}

const FIG_HUES = [204, 162, 28, 268, 340, 94, 186, 14];

function figure(name, { lead = false, size = 40, state = "idle" } = {}) {
  const hu = hash32(name), hue = FIG_HUES[hu % FIG_HUES.length];
  const sat = lead ? 10 : 34, lig = lead ? 32 : 46;
  const body = `hsl(${hue} ${sat}% ${lig}%)`;
  const shoulders = 3 + (hu >> 3) % 3;
  const visorW = 10 + (hu >> 6) % 6;
  const antenna = (hu >> 9) % 3 === 0;
  const sw = shoulders + 6;
  const w = size, h = size;
  // Same robot as the 3D office (DESIGN.md section 8): head, visor, antenna, shoulders, two arms.
  // Groups: f-all (hop), f-head (look / tilt), f-arm l / r (wave, type).
  const arm = (side) => `<rect class="f-arm ${side < 0 ? "l" : "r"}" x="${20 + side * (sw - 0.5) - 1.6}" y="27" width="3.2"
         height="9" rx="1.6" fill="${body}" opacity="${lead ? 1 : .88}"/>`;
  return `
  <svg class="figure ${state}" width="${w}" height="${h}" viewBox="0 0 40 40"
       role="img" aria-label="${esc(name)}">
    <g class="f-all">
    ${arm(-1)}${arm(1)}
    <g class="f-head">
    ${antenna ? `<line x1="20" y1="4" x2="20" y2="9" stroke="${body}"
         stroke-width="1.5" stroke-linecap="round"/>
       <circle cx="20" cy="3" r="1.6" fill="${body}"/>` : ""}
    <rect x="${20 - 8}" y="8" width="16" height="13" rx="${lead ? 3 : 6}"
          fill="${body}"/>
    <rect class="visor" x="${20 - visorW / 2}" y="13" width="${visorW}" height="3"
          rx="1.5" fill="var(--surface)" opacity=".92"/>
    </g>
    <path d="M${20 - shoulders - 6} 36 q0 -10 ${shoulders + 6} -10
             q${shoulders + 6} 0 ${shoulders + 6} 10 z" fill="${body}"
          opacity="${lead ? 1 : .88}"/>
    ${lead ? `<rect x="14" y="31" width="12" height="1.6" rx="0.8"
          fill="var(--surface)" opacity=".55"/>` : ""}
    </g>
  </svg>`;
}

// The figures follow the pointer with their heads (one listener for all of them),
// and hop when clicked. Skipped for touch, and when the person asks for less motion.
const FIG_LOOK = { raf: 0, x: 0, y: 0, on: false };
function figLook() {
  FIG_LOOK.raf = 0;
  document.querySelectorAll(".figure").forEach(f => {
    const r = f.getBoundingClientRect();
    if (!r.width || r.bottom < 0 || r.top > innerHeight) return;
    const dx = FIG_LOOK.x - (r.left + r.width / 2), dy = FIG_LOOK.y - (r.top + r.height * 0.3);
    const dist = Math.hypot(dx, dy);
    const k = FIG_LOOK.on && dist < 420 ? Math.max(-1, Math.min(1, dx / 160)) : 0;
    const v = FIG_LOOK.on && dist < 420 ? Math.max(-1, Math.min(1, dy / 160)) : 0;
    f.style.setProperty("--lx", k.toFixed(2));
    f.style.setProperty("--ly", v.toFixed(2));
  });
}
if (typeof document !== "undefined" && typeof matchMedia === "function") {
  const calm = matchMedia("(prefers-reduced-motion: reduce)");
  document.addEventListener("pointermove", e => {
    if (calm.matches || e.pointerType === "touch") return;
    FIG_LOOK.x = e.clientX; FIG_LOOK.y = e.clientY; FIG_LOOK.on = true;
    if (!FIG_LOOK.raf) FIG_LOOK.raf = requestAnimationFrame(figLook);
  }, { passive: true });
  document.addEventListener("pointerleave", () => { FIG_LOOK.on = false; if (!FIG_LOOK.raf) FIG_LOOK.raf = requestAnimationFrame(figLook); });
  document.addEventListener("click", e => {
    const f = e.target.closest && e.target.closest(".fig-wrap, .figure");
    const svg = f && (f.matches(".figure") ? f : f.querySelector(".figure"));
    if (!svg || calm.matches) return;
    svg.classList.remove("hop"); void svg.getBoundingClientRect(); svg.classList.add("hop");
    svg.addEventListener("animationend", ev => { if (ev.animationName === "fig-hop") svg.classList.remove("hop"); }, { once: false });
  });
}

function figureCard(a, { lead = false, state = "" } = {}) {
  const grants = [...(a.toolsets || []), ...(a.skills || [])];
  const title = `${a.nickname ? a.nickname + " (" + a.name + ")" : a.name}` +
                `${a.role ? " — " + a.role : ""}` +
                (grants.length ? "\nGrants: " + grants.join(", ") : "\nNo tools") +
                (a.manages && a.manages.length ? "\nLeads: " + a.manages.join(", ") : "") +
                (a.active === false ? "\nSwitched off" : "");
  return `<div class="fig-wrap ${lead ? "lead" : ""} ${state}${a.active === false ? " off" : ""}" data-agent="${esc(a.name)}"
               role="button" aria-label="${esc(title.replace(/\n/g, ". "))}"
               title="${esc(title)}">
            <span class="state"></span>
            ${figure(a.name, { lead, size: lead ? 46 : 40 })}
            <span class="nm">${esc(a.nickname || a.name)}</span>
            <span class="state-word" aria-live="polite">${a.active === false ? "off" : ""}</span>
          </div>`;
}
