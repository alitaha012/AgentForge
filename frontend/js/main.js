/* Wiring: everything above is declarations, this is what runs.
   Load order is set in index.html; this file must come last. */

/* ---------------------------------------------------------------- wiring */
$("composer").addEventListener("submit", async (e) => {
  e.preventDefault();
  const text = $("input").value.trim();
  if (!text || busy) return;
  $("input").value = "";
  $("input").style.height = "auto";
  busy = true; $("send").disabled = true;
  try {
    mode === "build" ? await sendBuild(text) : await sendRun(text);
  } catch (err) {
    // The message is already on screen, so the failure is attached to it
    // with a way to try again rather than replacing it with an error.
    failedSend(text, err);
  } finally {
    busy = false; $("send").disabled = false; $("input").focus();
  }
});

$("input").addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); $("composer").requestSubmit(); }
});

$("input").addEventListener("input", (e) => {
  e.target.style.height = "auto";
  e.target.style.height = Math.min(e.target.scrollHeight, 140) + "px";
});

$("tab-admin").onclick = () => setMode("admin");

$("tab-build").onclick = () => {
  $("btn-create").style.display = ""; $("btn-reset").style.display = "";
  setMode("build"); newSession();
};

$("tab-run").onclick = () => setMode("run");

$("btn-create").onclick = createTeam;

$("btn-reset").onclick = newSession;

$("btn-export").onclick = exportTeam;

$("btn-del-team").onclick = async () => {
  if (!activeTeam || runBusy) return;
  const b = $("btn-del-team");
  const name = $("teamsel").selectedOptions[0]?.textContent || "this team";
  // Armed per team: switching teams cancels it, so a confirm cannot carry
  // over to a team the person did not mean to delete.
  if (armedTeam !== activeTeam) {
    armedTeam = activeTeam;
    b.textContent = "Delete everything?";
    b.title = `Removes ${name}, its agents, their memories, its workspace `
            + `files and its run history. Cannot be undone.`;
    setTimeout(() => {
      if (armedTeam === activeTeam) { armedTeam = null; b.textContent = "Delete team"; }
    }, 5000);
    return;
  }
  b.disabled = true; b.textContent = "Deleting…";
  try {
    const out = await (await api(`/api/teams/${activeTeam}`,
                                 { method: "DELETE" })).json();
    bubble("system", `Deleted ${out.deleted}: its agents, their memories, `
      + `its workspace and ${out.runs || 0} run(s) of history.`);
    activeTeam = null; runSpec = null; picked = null;
    working.clear();
    await loadStatus();   // refills the selector and picks a remaining team
    renderTrace();
    loadFiles();
  } catch (e) {
    bubble("system", e.message || "Could not delete that team.");
  } finally {
    armedTeam = null; b.disabled = false; b.textContent = "Delete team";
  }
};

$("btn-retry").onclick = () => {
  if (!lastRunId || runBusy) return;
  bubble("you", "Retry what failed");
  streamRun(`/api/runs/${lastRunId}/resume`, null);
};

$("teamsel").onchange = (e) => {
  activeTeam = e.target.value;
  $("chat").innerHTML = "";
  bubble("system", "Your team is listening.");
  loadRunCrew();
  loadFiles();          // each team sees only its own folder
  armedTeam = null;
  $("btn-del-team").textContent = "Delete team";
};

for (const id of ["upl", "upl-dir"]) {
  $(id).onchange = (e) => {
    if (e.target.files.length) uploadFiles([...e.target.files]);
    e.target.value = "";  // so the same pick can be repeated after a removal
  };
}

wireDrops();

wireSplit();
wireVSplits();

// Settle on one of the two at startup and remember it, so the segmented
// control always has exactly one pressed button.
(() => {
  const choice = currentTheme();
  if (!prefs().theme) savePref("theme", choice);
  applyTheme(choice);
  renderAccountMenu();     // paint the rail and the segment before first use
})();

$("rail-acct").onclick = () => {
  renderAccountMenu();
  togglePop($("acct-menu"), $("rail-acct"), "right");
};

$("acct-out").onclick = doSignOut;

$("acct-revoke").onclick = async () => {
  try {
    const out = await (await api("/api/auth/sessions/revoke",
                                 { method: "POST" })).json();
    bubble("system", `Signed out of ${out.revoked} other session(s). `
                   + `This one is still open.`);
  } catch (e) {
    bubble("system", e.message || "Could not sign the others out.");
  }
  closePop();
  refreshSessions();
};

$("acct-add").onclick = () => switchTo("");

$("theme-seg").querySelectorAll("[data-theme]").forEach(b => b.onclick = () => {
  savePref("theme", b.dataset.theme);
  applyTheme(b.dataset.theme);
  renderAccountMenu();
});

/* One button for both kinds of upload, beside the message box. */
$("attach").onclick = () => togglePop($("attach-menu"), $("attach"), "above");

$("attach-files").onclick  = () => { closePop(); $("upl").click(); };

$("attach-folder").onclick = () => { closePop(); $("upl-dir").click(); };

document.addEventListener("pointerdown", (e) => {
  if (!openPop) return;
  if (!openPop.pop.contains(e.target) && !openPop.anchor.contains(e.target))
    closePop();
});

window.addEventListener("resize", closePop);

document.addEventListener("keydown", (e) => {
  const el = document.activeElement;

  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
    e.preventDefault(); $("input").focus(); return;
  }
  if (e.key === "Escape") {
    if (openPop) { const a = openPop.anchor; closePop(); a.focus(); return; }
    if (!$("keys").hidden) { $("keys").hidden = true; return; }
    if (picked) { pickAgent(picked); return; }     // closes the brief
    disarmAll();
    return;
  }
  if (typing(el)) return;                          // everything below is global

  if (e.key === "?") { e.preventDefault(); $("keys").hidden = !$("keys").hidden; }
  else if (e.key === "1") setMode("build");
  else if (e.key === "2") setMode("run");
  else if (e.key === "3" && $("tab-admin").style.display !== "none") setMode("admin");
});

$("keys-close").onclick = () => { $("keys").hidden = true; };

// Under 900px the right column is a section you can fold away to read.
$("right-head").onclick = () => {
  if (matchMedia("(max-width: 900px)").matches)
    $("right-pane").classList.toggle("collapsed");
};

wireAuthValidation();

// Come back to the mode you left, but never to Admin without the right.
(() => {
  const want = prefs().mode;
  if (want === "run" || (want === "admin"
      && $("tab-admin").style.display !== "none")) {
    // deferred: the tabs are only meaningful once the session is known
    setTimeout(() => { if (sessionId || activeTeam) setMode(want); }, 400);
  }
})();

document.addEventListener("focusin", (e) => {
  if (e.target.id !== "btn-del-team" && e.target.id !== "ed-delete") disarmAll();
});

$("mic").onclick = toggleRecording;
$("golive").onclick = liveToggle;

// Say up front if dictation is not installed, instead of on first press.
micSupported().then(s => {
  if (!s.available) {
    $("mic").classList.add("off");
    // Live mode is dictation plus a loop around it: without the one, the
    // other has nothing to hear. Say so on the button rather than letting
    // it fail on the first press.
    $("golive").disabled = true;
    $("golive").title = s.install || "Voice input is not set up";
    micLabel(s.install || "Voice input is not set up");
  } else {
    micLabel(`Record a message (${s.model} model, runs on this machine)`);
  }
});

/* -------------------------------------------------- the doorkeeper
   Eyes follow the cursor. It covers them while a password is being typed,
   and peeks only when you choose to reveal it — so what it can "see"
   matches what is actually on screen. */
(function keeper() {
  const svg = document.getElementById("keeper");
  if (!svg) return;
  const pupils = svg.querySelectorAll(".k-pupil");
  const still = matchMedia("(prefers-reduced-motion: reduce)").matches;
  const EYES = [{ x: 66, y: 54 }, { x: 94, y: 54 }];
  const REACH = 3.4;                       // how far a pupil may travel

  function look(clientX, clientY) {
    if (still) return;
    const r = svg.getBoundingClientRect();
    if (!r.width) return;
    pupils.forEach((p, i) => {
      // map the eye's own centre into page space, then aim at the cursor
      const cx = r.left + (EYES[i].x / 160) * r.width;
      const cy = r.top + (EYES[i].y / 136) * r.height;
      const dx = clientX - cx, dy = clientY - cy;
      const d = Math.hypot(dx, dy) || 1;
      const k = Math.min(1, d / 220) * REACH;
      p.style.transform = `translate(${(dx / d) * k}px, ${(dy / d) * k}px)`;
    });
  }

  window.addEventListener("mousemove", e => look(e.clientX, e.clientY));
  window.addEventListener("touchmove", e => {
    if (e.touches[0]) look(e.touches[0].clientX, e.touches[0].clientY);
  }, { passive: true });

  // an occasional blink, only while it is watching
  if (!still) setInterval(() => {
    if (svg.classList.contains("covering")) return;
    svg.classList.add("blinking");
    setTimeout(() => svg.classList.remove("blinking"), 150);
  }, 5200);

  const pass = document.getElementById("au-pass");
  const peek = document.getElementById("au-peek");

  function refresh() {
    const hidden = pass.type === "password";
    const busy = document.activeElement === pass || pass.value.length > 0;
    svg.classList.toggle("covering", hidden && busy);
  }

  ["focus", "blur", "input"].forEach(ev => pass.addEventListener(ev, refresh));
  document.getElementById("au-user").addEventListener("focus", refresh);

  peek.addEventListener("click", () => {
    const show = pass.type === "password";
    pass.type = show ? "text" : "password";
    peek.setAttribute("aria-pressed", String(show));
    peek.setAttribute("aria-label", show ? "Hide password" : "Show password");
    peek.title = show ? "Hide password" : "Show password";
    refresh();
    pass.focus();
  });

  // starting a fresh sign-in should not leave the password exposed
  window.resetPeek = () => {
    pass.type = "password";
    peek.setAttribute("aria-pressed", "false");
    peek.setAttribute("aria-label", "Show password");
    refresh();
  };
  refresh();
})();

$("authform").addEventListener("submit", async (e) => {
  e.preventDefault();
  const u = $("au-user").value.trim(), pw = $("au-pass").value;
  if (!u || !pw) { $("au-err").textContent = "Both fields are required."; return; }
  $("au-go").disabled = true; $("au-err").textContent = "";
  try {
    const path = authMode === "signup" ? "/api/auth/signup" : "/api/auth/login";
    const r = await fetch(API + path, {
      method: "POST", credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ username: u, password: pw }),
    });
    const j = await r.json().catch(() => ({}));
    if (!r.ok) { $("au-err").textContent = j.detail || "Could not sign in."; return; }
    $("au-pass").value = "";
    $("whoami").textContent = j.username;
    rememberAccount(j.username); renderAccountMenu();
    hideGate();
    await start();
  } catch (err) { $("au-err").textContent = err.message; }
  finally { $("au-go").disabled = false; }
});

$("au-swap").onclick = (e) => { e.preventDefault(); authMode = authMode === "signup" ? "login" : "signup"; renderAuthMode(); };

(async () => {
  if (await checkAuth()) await start();
  setInterval(() => { if (!$("gate").classList.contains("hidden")) return; loadStatus(); }, 20000);
})();
