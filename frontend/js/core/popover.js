/* Small panels that hang off a button. */

/* ===== popovers =========================================================
   Anchored to the control that opened them, closed by Esc, by clicking away,
   and by opening the other one. Position is computed rather than absolute in
   CSS so the menu stays on screen next to a rail button at any height. */
let openPop = null;

function placePop(pop, anchor, side) {
  const a = anchor.getBoundingClientRect();
  pop.hidden = false;                       // measure only once it is laid out
  const box = pop.getBoundingClientRect();
  let top, left;
  if (side === "right") {                   // rail: beside the button
    left = a.right + 8;
    top = Math.min(a.top, window.innerHeight - box.height - 8);
  } else {                                  // composer: above the button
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
