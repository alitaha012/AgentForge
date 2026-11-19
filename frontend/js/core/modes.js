/* Build, Run, Admin: which surface is showing. */

/* ---------------------------------------------------------------- modes */
function setMode(m) {
  mode = m;
  savePref("mode", m);                       // come back where you left off
  for (const [id, name] of [["tab-build", "build"], ["tab-run", "run"],
                            ["tab-admin", "admin"]]) {
    const on = m === name;
    $(id).classList.toggle("on", on);
    $(id).setAttribute("aria-selected", String(on));
  }
  $("buildbar").style.display = m === "build" ? "flex" : "none";
  $("runbar").style.display = m === "run" ? "flex" : "none";
  $("stage").style.display = m === "build" ? "flex" : "none";
  $("crew").style.display = m === "admin" ? "none" : "flex";
  $("files").style.display = (m === "admin") ? "none" : "block";
  // a grip with nothing on the other side of it is a control that does
  // nothing, so it follows the pane it resizes
  $("crew-grip").style.display = m === "admin" ? "none" : "block";
  $("files-grip").style.display = m === "admin" ? "none" : "block";
  $("tfilter").hidden = m !== "run";
  if (m === "admin") { loadAdmin(); return; }
  $("left-title").textContent = m === "build" ? "Describe the work" : "Talk to your team";
  $("right-title").textContent = m === "build" ? "The team" : "Live trace";
  $("input").placeholder = m === "build"
    ? "Describe the work in your own words" : "Give your team something to do";
  if (m === "run") {
    $("right").innerHTML = `<div class="empty">Each delegation, tool call and result appears here as it happens.</div>`;
    $("chat").innerHTML = "";
    bubble("system", "Your team is listening.");
    picked = null; runEvents = [];
    loadRunCrew();
  }
  resetFilesNote();
  loadFiles();
}
