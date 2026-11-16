/* What survives a reload. */

/* ===== what survives a reload ==========================================
   Theme, split ratio, trace filters and last mode. Everything here is a
   display preference, never anything about the user's teams: those live on
   the server, where another device can see them. */
const SAVE = "agentforge.ui";

function prefs() {
  try { return JSON.parse(localStorage.getItem(SAVE) || "{}"); }
  catch { return {}; }          // corrupt or blocked storage is not fatal
}

function savePref(k, v) {
  try {
    const all = prefs(); all[k] = v;
    localStorage.setItem(SAVE, JSON.stringify(all));
  } catch { /* private mode: the session still works, it just forgets */ }
}
