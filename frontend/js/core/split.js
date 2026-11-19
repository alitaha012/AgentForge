/* The draggable divider between the two panes. */

/* ===== the draggable divider =========================================== */
function wireSplit() {
  const main = document.querySelector("main"), bar = $("divider");
  if (!main || !bar) return;
  const setRatio = (r) => {
    const clamped = Math.min(3.2, Math.max(0.8, r));   // neither pane vanishes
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
    // ratio of left to right, which is exactly what the grid wants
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
  // the divider is focusable, so it answers the arrow keys too
  bar.addEventListener("keydown", (e) => {
    const cur = parseFloat(
      getComputedStyle(main).getPropertyValue("--split")) || 1.6;
    if (e.key === "ArrowLeft")  savePref("split", setRatio(cur - 0.1));
    else if (e.key === "ArrowRight") savePref("split", setRatio(cur + 0.1));
    else return;
    e.preventDefault();
  });
}


/* ===== resizable panes, vertically ===================================== */
/* The same idea as the divider above, for a pane stacked above or below
   another. Written once and applied to each: a run with seven agents fills
   the crew strip, a long run fills the trace, and a workspace with a dozen
   files needs more room than one with two -- all three compete for the same
   column, and which one matters is the person's call, not a fixed ratio.

   The handle resizes the element it is attached to, through a height set on
   that element. Everything else in the column keeps flexing around it. */
function wireVSplit(handleId, paneId, key, opts) {
  const pane = $(paneId);
  if (!pane) return;
  // More than one thing can be the handle. A 1px hairline is honest but
  // hard to hit; the pane's own header is a big obvious target, and a
  // person reaching for "the edge of the workspace" finds one of them.
  const ids = Array.isArray(handleId) ? handleId : [handleId];
  const bars = ids.map(i => $(i)).filter(Boolean);
  if (!bars.length) return;
  const bar = bars[0];
  const o = opts || {};
  const min = o.min || 64, max = o.max || 520, start = o.start || 0;
  const below = o.below === true;         // handle sits above its pane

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
    // dragging the handle away from the pane makes the pane bigger
    const delta = below ? (at - e.clientY) : (e.clientY - at);
    setH(from + delta);
  };
  const onDown = (e) => {
    // a control inside a header is still a control
    if (e.target.closest("button, input, label, a, select")) return;
    dragging = true; from = current(); at = e.clientY;
    bar.classList.add("dragging");
    // "dragging" suppresses text selection for both axes; "vdragging"
    // carries the row cursor, so a column drag does not claim it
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
  // capture can be lost (a pane re-render, a dropped pointer); the window
  // is the backstop so a drag can never get stuck "on"
  window.addEventListener("pointermove", move);
  window.addEventListener("pointerup", stop);
  // double-click returns it to the height the stylesheet chose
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
