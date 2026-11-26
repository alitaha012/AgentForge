function say(agentName, text, fault) {
  const el = document.querySelector(`.fig-wrap[data-agent="${CSS.escape(agentName)}"]`);
  if (!el) return;
  el.querySelectorAll(".bubble").forEach(b => b.remove());
  const b = document.createElement("div");
  b.className = "bubble" + (fault ? " fault" : "");
  b.textContent = text.length > 150 ? text.slice(0, 147).trimEnd() + "…" : text;
  el.appendChild(b);
  requestAnimationFrame(() => b.classList.add("show"));
  clearTimeout(el._sayTimer);
  el._sayTimer = setTimeout(() => {
    b.classList.remove("show");
    setTimeout(() => b.remove(), 250);
  }, fault ? 9000 : 6000);
}

function speakEvent(ev) {
  const first = (s, n) => (s || "").split("\n")[0].slice(0, n);
  switch (ev.kind) {
    case "delegate":    say(ev.to, first(ev.text, 150)); break;
    case "manages":     say(ev.agent, `Bringing in ${first(ev.text, 90)}`); break;
    case "tool_grant":  say(ev.agent, `Using ${first(ev.text, 90)}`); break;
    case "tool_call":   say(ev.agent, first(ev.text, 120)); break;
    case "agent_result":say(ev.agent, first(ev.text, 150)); break;
    case "final":       say(ev.agent, first(ev.text, 150)); break;
    case "retry":       say(ev.agent, first(ev.text, 120), true); break;
    case "fallback":    say(ev.agent, first(ev.text, 120)); break;
    case "error":       if (ev.agent) say(ev.agent, first(ev.text, 150), true); break;
  }
}


let hiddenKinds = new Set(prefs().hiddenKinds || []);

let followTrace = prefs().follow !== false;

const KIND_WORD = {
  delegate: "handed to", thinking: "thinking", tool_call: "used a tool",
  tool_result: "tool answered", agent_result: "answered", final: "final answer",
  error: "failed", blocked: "blocked", reused: "reused", parallel: "in parallel",
  resumed: "resumed", run_started: "started",
  retry: "retrying", fallback: "switched model", model_chosen: "model",
  produced: "delivered", unverified: "unverified", renamed: "renamed",
  ungrounded: "not from the data", stale_files: "left over",
  plan: "plan", parallel: "in parallel",
  files_produced: "files from this run",
  approval_requested: "needs your OK", approval_decided: "approval",
  memory_saved: "kept for next time",
};

function renderFilters() {
  const bar = $("tfilter");
  const kinds = [...new Set(runEvents.map(e => e.kind))];
  bar.hidden = kinds.length === 0;
  if (bar.hidden) return;
  bar.innerHTML = kinds.map(k => {
    const on = !hiddenKinds.has(k);
    return `<button data-kind="${esc(k)}" aria-pressed="${on}">`
         + `${esc(KIND_WORD[k] || k)}</button>`;
  }).join("")
    + `<span class="grow"></span>`
    + `<button class="follow" id="follow" aria-pressed="${followTrace}"`
    + ` title="Scroll to each new step as it arrives">follow</button>`;

  bar.querySelectorAll("[data-kind]").forEach(b => b.onclick = () => {
    const k = b.dataset.kind;
    hiddenKinds.has(k) ? hiddenKinds.delete(k) : hiddenKinds.add(k);
    savePref("hiddenKinds", [...hiddenKinds]);
    renderTrace();
  });
  $("follow").onclick = () => {
    followTrace = !followTrace;
    savePref("follow", followTrace);
    renderFilters();
    if (followTrace) $("right").scrollTop = $("right").scrollHeight;
  };
}

function renderTrace() {
  const sp = runSpec || spec;
  const a = picked && agentByName(sp, picked);
  const box = $("right");

  const nearBottom = box.scrollHeight - box.scrollTop - box.clientHeight < 40;

  let shown = picked
    ? runEvents.filter(e => e.agent === picked || e.to === picked)
    : runEvents;
  shown = shown.filter(e => !hiddenKinds.has(e.kind));

  const head = picked
    ? `<div class="filterbar">Showing ${shown.length} of ${runEvents.length} steps
         <button id="clear-filter">Show every agent</button></div>`
    : "";
  box.innerHTML =
    runStatHtml() + head +
    (shown.map(evHtml).join("") ||
     (runEvents.length
       ? `<div class="empty">Every kind of step is hidden. Turn one back on above.</div>`
       : `<div class="empty">Each delegation, tool call and result appears here as it happens.</div>`))
    + (a ? briefHtml(a) : "");
  renderFilters();
  wireTraceRows();
  wireBrief();
  if (followTrace && nearBottom && !picked) box.scrollTop = box.scrollHeight;
}

const CLIP = 260;

function evHtml(ev) {
  const who = ev.kind === "delegate" ? `${ev.agent} → ${ev.to}`
                                     : (ev.agent || ev.kind);
  const text = ev.text || "";


  if (ev.kind === "plan" && Array.isArray(ev.steps) && ev.steps.length) {
    const steps = ev.steps.map(s =>
      `<li class="st-${esc(s.state || "next")}">${esc(s.text || "")}</li>`
    ).join("");
    return `<div class="ev plan" data-text="${esc(text)}">`
         + `<button class="copy" type="button" aria-label="Copy this step">copy</button>`
         + `<div class="k">${esc(KIND_WORD.plan)} · ${esc(ev.agent || "")}</div>`
         + `<ol class="plan-steps">${steps}</ol></div>`;
  }
  const long = text.length > CLIP;

  const body = long
    ? `<span class="clip">${esc(text.slice(0, CLIP))}… `
      + `<button class="more" type="button">show all</button></span>`
      + `<span class="full">${esc(text)}</span>`
    : esc(text);
  return `<div class="ev ${ev.kind}" data-text="${esc(text)}">`
       + `<button class="copy" type="button" aria-label="Copy this step">copy</button>`
       + `<div class="k">${esc(KIND_WORD[ev.kind] || ev.kind)} · ${esc(who)}</div>`
       + body + `</div>`;
}


let traceWired = false;

function wireTraceRows() {
  if (traceWired) return;
  const box = $("right");
  if (!box) return;
  traceWired = true;
  box.addEventListener("click", async (e) => {
    const more = e.target.closest(".more");
    if (more) {
      const row = more.closest(".ev");
      if (row) row.classList.add("open");
      return;
    }
    const copy = e.target.closest(".copy");
    if (!copy) return;
    const row = copy.closest(".ev");
    try {
      await navigator.clipboard.writeText((row && row.dataset.text) || "");
      copy.textContent = "copied";
      setTimeout(() => { copy.textContent = "copy"; }, 1200);
    } catch {
      copy.textContent = "press Ctrl+C";
    }
  });
}
