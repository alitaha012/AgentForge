(function () {
  const REDUCED = matchMedia("(prefers-reduced-motion: reduce)");
  const RIPPLE = "button.primary, button.ghost, button.row, button.danger, .chip, .tabs button, .paneswitch button, .filterbar button";

  document.addEventListener("pointerdown", (e) => {
    if (REDUCED.matches || e.button > 0) return;
    const b = e.target.closest && e.target.closest(RIPPLE);
    if (!b || b.disabled) return;
    b.classList.add("rp");
    const r = b.getBoundingClientRect();
    const d = Math.max(r.width, r.height) * 2;
    const s = document.createElement("span");
    s.className = "ripple";
    s.style.cssText = `width:${d}px;height:${d}px;left:${e.clientX - r.left - d / 2}px;top:${e.clientY - r.top - d / 2}px`;
    b.append(s);
    s.addEventListener("animationend", () => s.remove());
    setTimeout(() => s.remove(), 700);
  }, { passive: true });

  const composer = document.getElementById("composer");
  if (composer) composer.addEventListener("submit", () => {
    composer.classList.remove("sent");
    void composer.offsetWidth;
    composer.classList.add("sent");
    setTimeout(() => composer.classList.remove("sent"), 400);
  });

  const main = document.querySelector("main");
  const narrow = matchMedia("(max-width: 1023px)");
  if (main) {
    let last = main.dataset.pane || "chat";
    new MutationObserver(() => {
      const cur = main.dataset.pane || "chat";
      if (cur === last) return;
      const pane = document.getElementById(cur === "right" ? "right-pane" : "chat-pane");
      const cls = cur === "right" ? "slide-r" : "slide-l";
      last = cur;
      if (!pane || REDUCED.matches) return;
      pane.classList.remove("slide-l", "slide-r");
      void pane.offsetWidth;
      pane.classList.add(cls);
      setTimeout(() => pane.classList.remove(cls), 400);
    }).observe(main, { attributes: true, attributeFilter: ["data-pane"] });

    let sx = 0, sy = 0, live = false;
    main.addEventListener("touchstart", (e) => {
      live = narrow.matches && e.touches.length === 1 &&
        !(e.target.closest && e.target.closest("textarea, input, select, canvas, .crew, [data-noswipe]"));
      if (live) { sx = e.touches[0].clientX; sy = e.touches[0].clientY; }
    }, { passive: true });
    main.addEventListener("touchend", (e) => {
      if (!live) return;
      live = false;
      const t = e.changedTouches[0];
      const dx = t.clientX - sx, dy = t.clientY - sy;
      if (Math.abs(dx) < 64 || Math.abs(dx) < Math.abs(dy) * 1.5) return;
      const want = dx < 0 ? "right" : "chat";
      if ((main.dataset.pane || "chat") === want) return;
      const btn = document.querySelector(`#paneswitch button[data-pane="${want}"]`);
      if (btn) btn.click();
    }, { passive: true });
  }
})();
