function showGate(mode) {
  authMode = mode || authMode;
  $("gate").classList.remove("hidden");
  renderAuthMode();
  setTimeout(() => $("au-user").focus(), 30);
}

function hideGate() { $("gate").classList.add("hidden"); }

function renderAuthMode() {
  const signup = authMode === "signup";
  if (window.resetPeek) window.resetPeek();
  $("auth-title").textContent = signup ? "Create your account" : "Sign in";
  $("auth-sub").textContent = signup
    ? "Your password is hashed before it is stored — it is never saved anywhere in readable form. Minimum 10 characters."
    : "Your agents are private to your account.";
  $("au-go").textContent = signup ? "Create account" : "Sign in";
  $("au-swaptext").textContent = signup ? "Already have an account?" : "No account yet?";
  $("au-swap").textContent = signup ? "Sign in" : "Create one";
  $("au-pass").setAttribute("autocomplete", signup ? "new-password" : "current-password");
  $("au-err").textContent = "";
}

async function checkAuth() {
  try {
    const me = await (await fetch(`${API}/api/auth/me`, { credentials: "same-origin" })).json();
    if (me.signed_in) {
      hideGate();
      $("whoami").textContent = me.username;
      rememberAccount(me.username); renderAccountMenu();
      return true;
    }
    showGate(me.any_accounts ? "login" : "signup");
  } catch { showGate("login"); }
  return false;
}

/* Sign-in validates when a field is left, not on every keystroke: telling
   someone their password is too short while they are still typing it is
   noise, not help. */
function wireAuthValidation() {
  const user = $("au-user"), pass = $("au-pass"), err = $("au-err");
  if (!user || !pass) return;
  const problem = () => {
    if (user.value.trim().length < 3) return "Usernames are at least 3 characters.";
    if (pass.value.length < 10) return "Passwords are at least 10 characters.";
    return "";
  };
  const check = () => {
    const p = problem();
    const btn = $("au-go");
    if (btn) btn.disabled = !!p;
    return p;
  };
  for (const el of [user, pass]) {
    el.addEventListener("blur", () => {
      const p = check();
      if (p && el.value) err.textContent = p;
    });
    el.addEventListener("input", () => {
      check();
      if (err.textContent) err.textContent = "";   // clear once they act
    });
  }
  check();
}

async function start() {
  await loadStatus();
  await newSession();
}
