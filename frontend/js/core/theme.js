/* Light or dark. One of them is always pinned. */

/* ===== theme ============================================================
   An explicit choice wins over the system preference; with nothing stored
   the system decides, which is why the attribute is removed rather than set
   to a third value. */
/* Which theme is in force. There are two, and one of them is always pinned:
   the first visit takes the machine's current preference as its starting
   point and then stops following it, so the app never changes appearance
   underneath someone mid-task. */
function currentTheme() {
  return prefs().theme
      || (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light");
}

function applyTheme(choice) {
  const root = document.documentElement;
  if (choice === "light" || choice === "dark") root.dataset.theme = choice;
  else delete root.dataset.theme;
}
