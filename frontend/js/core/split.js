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
