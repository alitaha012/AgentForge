/* How many places this account is open. Shown rather than hidden behind a
   settings page: an extra session is the first sign of a stolen password. */
async function refreshSessions() {
  const label = $("sess-label"), btn = $("acct-revoke");
  if (!($("whoami") || {}).textContent) {
    label.textContent = ""; btn.style.display = "none"; return;
  }
  try {
    const { sessions } = await (await api("/api/auth/sessions")).json();
    const n = sessions.length;
    label.textContent = n === 1
      ? "Signed in on this device only"
      : `Signed in on ${n} devices`;
    btn.style.display = n > 1 ? "" : "none";
  } catch {
    label.textContent = ""; btn.style.display = "none";
  }
}

/* ===== accounts =========================================================
   Only usernames are remembered, never a password or a token: this is a
   convenience for typing, not a second place to be signed in from. */
function knownAccounts() { return prefs().accounts || []; }

function rememberAccount(name) {
  if (!name) return;
  const list = [name, ...knownAccounts().filter(n => n !== name)].slice(0, 5);
  savePref("accounts", list);
}

function renderAccountMenu() {
  const me = ($("whoami") && $("whoami").textContent.trim()) || "";
  $("acct-name").textContent = me || "Not signed in";
  $("rail-initial").textContent = me ? me[0].toUpperCase() : "·";
  $("rail-acct").setAttribute("aria-label",
    me ? `Account: ${me}` : "Account and appearance");

  const others = knownAccounts().filter(n => n !== me);
  $("acct-switch-label").style.display = others.length ? "" : "none";
  $("acct-list").innerHTML = others.map(n =>
    `<button class="row" type="button" role="menuitem" data-user="${esc(n)}">
       <span class="u">${esc(n)}</span><span class="m">switch</span>
     </button>`).join("");
  $("acct-list").querySelectorAll("[data-user]").forEach(b =>
    b.onclick = () => switchTo(b.dataset.user));

  const choice = currentTheme();
  $("theme-seg").querySelectorAll("[data-theme]").forEach(b =>
    b.setAttribute("aria-pressed", String(b.dataset.theme === choice)));
  refreshSessions();
}

/* Switching is signing out and coming back as someone else: there is no
   second session to keep warm, so say so by doing exactly that, with the
   name already filled in. */
async function switchTo(name) {
  closePop();
  try {
    await fetch(`${API}/api/auth/logout`,
                { method: "POST", credentials: "same-origin" });
  } catch { /* already signed out is not a failure */ }
  sessionId = null; activeTeam = null; spec = null;
  $("chat").innerHTML = ""; $("whoami").textContent = "";
  renderAccountMenu();
  showGate("login");
  const user = $("au-user");
  if (user) { user.value = name; }
  const pass = $("au-pass");
  if (pass) { pass.value = ""; pass.focus(); }
  const err = $("au-err");
  if (err) err.textContent = `Signing in as ${name}. Enter the password.`;
}

async function doSignOut() {
  closePop();
  await fetch(`${API}/api/auth/logout`,
              { method: "POST", credentials: "same-origin" });
  sessionId = null; activeTeam = null; spec = null; progress = null; built = null;
  $("chat").innerHTML = ""; $("whoami").textContent = "";
  renderAccountMenu();
  showGate("login");
}
