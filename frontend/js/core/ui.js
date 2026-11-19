function typing(el) {
  return el && (el.tagName === "TEXTAREA" || el.tagName === "INPUT"
                || el.isContentEditable);
}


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
