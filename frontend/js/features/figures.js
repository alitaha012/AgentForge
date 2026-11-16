/* ---------------------------------------------------------------- figures
   An agent's appearance is derived from its name, so the same agent looks the
   same every time. Abstract shapes, not faces: this is a console. */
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
  const shoulders = 3 + (hu >> 3) % 3;          // 3..5  silhouette variation
  const visorW = 10 + (hu >> 6) % 6;            // 10..15
  const antenna = (hu >> 9) % 3 === 0;
  const w = size, h = size;
  return `
  <svg class="figure ${state}" width="${w}" height="${h}" viewBox="0 0 40 40"
       role="img" aria-label="${esc(name)}">
    ${antenna ? `<line x1="20" y1="4" x2="20" y2="9" stroke="${body}"
         stroke-width="1.5" stroke-linecap="round"/>
       <circle cx="20" cy="3" r="1.6" fill="${body}"/>` : ""}
    <rect x="${20 - 8}" y="8" width="16" height="13" rx="${lead ? 3 : 6}"
          fill="${body}"/>
    <rect class="visor" x="${20 - visorW / 2}" y="13" width="${visorW}" height="3"
          rx="1.5" fill="var(--surface)" opacity=".92"/>
    <path d="M${20 - shoulders - 6} 36 q0 -10 ${shoulders + 6} -10
             q${shoulders + 6} 0 ${shoulders + 6} 10 z" fill="${body}"
          opacity="${lead ? 1 : .88}"/>
    ${lead ? `<rect x="14" y="31" width="12" height="1.6" rx="0.8"
          fill="var(--surface)" opacity=".55"/>` : ""}
  </svg>`;
}

function figureCard(a, { lead = false, state = "" } = {}) {
  const grants = [...(a.toolsets || []), ...(a.skills || [])];
  const title = `${a.nickname ? a.nickname + " (" + a.name + ")" : a.name}` +
                `${a.role ? " — " + a.role : ""}` +
                (grants.length ? "\nGrants: " + grants.join(", ") : "\nNo tools") +
                (a.manages && a.manages.length ? "\nLeads: " + a.manages.join(", ") : "");
  return `<div class="fig-wrap ${lead ? "lead" : ""} ${state}" data-agent="${esc(a.name)}"
               role="button" aria-label="${esc(title.replace(/\n/g, ". "))}"
               title="${esc(title)}">
            <span class="state"></span>
            ${figure(a.name, { lead, size: lead ? 46 : 40 })}
            <span class="nm">${esc(a.nickname || a.name)}</span>
            <span class="state-word" aria-live="polite"></span>
          </div>`;
}
