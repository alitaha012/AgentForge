const SAVE = "agentforge.ui";

function prefs() {
  try { return JSON.parse(localStorage.getItem(SAVE) || "{}"); }
  catch { return {}; }
}

function savePref(k, v) {
  try {
    const all = prefs(); all[k] = v;
    localStorage.setItem(SAVE, JSON.stringify(all));
  } catch {  }
}
