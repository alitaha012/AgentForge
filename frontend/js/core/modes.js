function setMode(m) {
  mode = m;
  savePref("mode", m);
  if (m !== "dashboard") dashStop();
  const sideHidden = m === "admin" || m === "dashboard";
  for (const [id, name] of [["tab-build", "build"], ["tab-run", "run"],
                            ["tab-dashboard", "dashboard"], ["tab-admin", "admin"]]) {
    const on = m === name;
    $(id).classList.toggle("on", on);
    $(id).setAttribute("aria-selected", String(on));
  }
  $("buildbar").style.display = m === "build" ? "flex" : "none";
  $("runbar").style.display = m === "run" ? "flex" : "none";
  $("stage").style.display = m === "build" ? "flex" : "none";
  const chatOn = m === "build" || m === "run";
  $("composer").style.display = chatOn ? "" : "none";
  const bot = $("btn-builderbot");
  if (bot) bot.style.display = m === "build" ? "" : "none";
  const wake = document.querySelector(".wakebar");
  if (wake) wake.style.display = chatOn ? "" : "none";
  $("crew").style.display = sideHidden ? "none" : "flex";
  $("files").style.display = sideHidden ? "none" : "block";


  $("crew-grip").style.display = sideHidden ? "none" : "block";
  $("files-grip").style.display = sideHidden ? "none" : "block";
  $("tfilter").hidden = m !== "run";
  if (typeof syncMapView === "function") syncMapView();
  if (m === "admin") { loadAdmin(); return; }
  if (m === "dashboard") { loadDashboard(); return; }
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
