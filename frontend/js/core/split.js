function wireSplit() {
  const main = document.querySelector("main"), bar = $("divider");
  if (!main || !bar) return;
  const setRatio = (r) => {
    const clamped = Math.min(3.2, Math.max(0.8, r));
    main.style.setProperty("--split", clamped + "fr");
    return clamped;
  };
  const stored = prefs().split;
  if (stored) setRatio(stored);

  let dragging = false;
  const move = (e) => {
    if (!dragging) return;
    const box = main.getBoundingClientRect();
    const x = Math.min(box.right - 240, Math.max(box.left + 320, e.clientX));

    setRatio((x - box.left) / Math.max(1, box.right - x));
  };
  bar.addEventListener("pointerdown", (e) => {
    dragging = true; bar.classList.add("dragging");
    main.classList.add("dragging"); bar.setPointerCapture(e.pointerId);
  });
  bar.addEventListener("pointermove", move);
  bar.addEventListener("pointerup", () => {
    dragging = false; bar.classList.remove("dragging");
    main.classList.remove("dragging");
    const cur = parseFloat(getComputedStyle(main).getPropertyValue("--split"));
    if (cur) savePref("split", cur);
  });
  bar.addEventListener("dblclick", () => {
    setRatio(1.6); savePref("split", 1.6);
  });

  bar.addEventListener("keydown", (e) => {
    const cur = parseFloat(
      getComputedStyle(main).getPropertyValue("--split")) || 1.6;
    if (e.key === "ArrowLeft")  savePref("split", setRatio(cur - 0.1));
    else if (e.key === "ArrowRight") savePref("split", setRatio(cur + 0.1));
    else return;
    e.preventDefault();
  });
}


function wireVSplit(handleId, paneId, key, opts) {
  const pane = $(paneId);
  if (!pane) return;


  const ids = Array.isArray(handleId) ? handleId : [handleId];
  const bars = ids.map(i => $(i)).filter(Boolean);
  if (!bars.length) return;
  const bar = bars[0];
  const o = opts || {};
  const min = o.min || 64, max = o.max || 520, start = o.start || 0;
  const below = o.below === true;

  const setH = (px) => {
    const v = Math.round(Math.min(max, Math.max(min, px)));
    pane.style.height = v + "px";
    pane.style.flex = "0 0 auto";
    return v;
  };
  const current = () => pane.getBoundingClientRect().height;

  const stored = prefs()[key];
  if (stored) setH(stored);

  let dragging = false, from = 0, at = 0;
  const move = (e) => {
    if (!dragging) return;

    const delta = below ? (at - e.clientY) : (e.clientY - at);
    setH(from + delta);
  };
  const onDown = (e) => {

    if (e.target.closest("button, input, label, a, select")) return;
    dragging = true; from = current(); at = e.clientY;
    bar.classList.add("dragging");


    document.querySelector("main").classList.add("dragging", "vdragging");
    try { e.currentTarget.setPointerCapture(e.pointerId); } catch {}
    e.preventDefault();
  };
  const stop = () => {
    if (!dragging) return;
    dragging = false; bar.classList.remove("dragging");
    document.querySelector("main").classList.remove("dragging", "vdragging");
    savePref(key, Math.round(current()));
  };
  for (const b of bars) {
    b.addEventListener("pointerdown", onDown);
    b.addEventListener("pointermove", move);
    b.addEventListener("pointerup", stop);
    b.addEventListener("pointercancel", stop);
  }


  window.addEventListener("pointermove", move);
  window.addEventListener("pointerup", stop);

  bar.addEventListener("dblclick", () => {
    pane.style.height = ""; pane.style.flex = "";
    if (start) setH(start);
    savePref(key, start || 0);
  });
  bar.addEventListener("keydown", (e) => {
    const step = e.shiftKey ? 48 : 16;
    if (e.key === "ArrowUp") savePref(key, setH(current() - step));
    else if (e.key === "ArrowDown") savePref(key, setH(current() + step));
    else return;
    e.preventDefault();
  });
}


function wireVSplits() {
  wireVSplit("crew-grip", "crew", "crewH", { min: 56, max: 420 });
  wireVSplit(["files-grip", "files-head"], "files", "filesH",
             { min: 56, max: 460, below: true });
}
