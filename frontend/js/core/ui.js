/* Odds and ends the rest of the interface leans on. */

/* ===== keyboard =========================================================
   The rule throughout: a shortcut never fires while the person is typing,
   except the ones that belong to the composer itself. */
function typing(el) {
  return el && (el.tagName === "TEXTAREA" || el.tagName === "INPUT"
                || el.isContentEditable);
}

/* Every armed destructive button goes back to sleep together: on Esc, and
   whenever focus leaves it. An armed delete that stays armed is a trap. */
function disarmAll() {
  const team = $("btn-del-team");
  if (team && team.textContent !== "Delete team") {
    armedTeam = null; team.textContent = "Delete team";
  }
  const agent = document.getElementById("ed-delete");
  if (agent && agent.textContent !== "Delete this agent") {
    agent.textContent = "Delete this agent";
    agent.dispatchEvent(new CustomEvent("disarm"));
  }
}
