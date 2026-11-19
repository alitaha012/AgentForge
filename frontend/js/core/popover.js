let openPop = null;

function placePop(pop, anchor, side) {
  const a = anchor.getBoundingClientRect();
  pop.hidden = false;
  const box = pop.getBoundingClientRect();
  let top, left;
  if (side === "right") {
    left = a.right + 8;
    top = Math.min(a.top, window.innerHeight - box.height - 8);
  } else {
    left = Math.min(a.left, window.innerWidth - box.width - 8);
    top = a.top - box.height - 8;
  }
  pop.style.left = Math.max(8, left) + "px";
  pop.style.top = Math.max(8, top) + "px";
}

function togglePop(pop, anchor, side) {
  const show = pop.hidden;
  closePop();
  if (!show) return;
  placePop(pop, anchor, side);
  anchor.setAttribute("aria-expanded", "true");
  openPop = { pop, anchor };
  (pop.querySelector("button") || pop).focus();
}

function closePop() {
  if (!openPop) return;
  openPop.pop.hidden = true;
  openPop.anchor.setAttribute("aria-expanded", "false");
  openPop = null;
}
