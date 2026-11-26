// "Was this good?" under a finished run. The comment goes to the team's
// supervisor on its next runs, so mistakes are not repeated.

function ratingBox() { return document.getElementById("rating"); }

function hideRating() {
  const box = ratingBox();
  if (box) { box.hidden = true; box.dataset.run = ""; }
}

function showRating(runId) {
  const box = ratingBox();
  if (!box || !runId) return;
  box.dataset.run = runId;
  box.hidden = false;
  box.querySelector("#rate-form").hidden = true;
  box.querySelector("#rate-note").textContent = "";
  box.querySelectorAll(".rate-btn").forEach(b => { b.disabled = false; b.setAttribute("aria-pressed", "false"); });
}

async function sendRating(rating, comment) {
  const box = ratingBox();
  const run = box && box.dataset.run;
  if (!run) return;
  const note = box.querySelector("#rate-note");
  try {
    await api(`/api/runs/${run}/feedback`, {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ rating, comment: comment || "" }),
    });
    note.textContent = rating > 0 ? "Thanks. Noted." : "Thanks. The team will see this next run.";
    box.querySelector("#rate-form").hidden = true;
  } catch (e) { note.textContent = e.message || "Could not save that."; }
}

function initRating() {
  const box = ratingBox();
  if (!box || box.dataset.ready) return;
  box.dataset.ready = "1";
  const good = box.querySelector("#rate-good"), bad = box.querySelector("#rate-bad");
  const form = box.querySelector("#rate-form");
  good.onclick = () => {
    good.setAttribute("aria-pressed", "true"); bad.setAttribute("aria-pressed", "false");
    form.hidden = true; sendRating(1, "");
  };
  bad.onclick = () => {
    bad.setAttribute("aria-pressed", "true"); good.setAttribute("aria-pressed", "false");
    form.hidden = false; box.querySelector("#rate-text").focus();
  };
  box.querySelector("#rate-send").onclick = () =>
    sendRating(-1, box.querySelector("#rate-text").value.trim());
}

document.addEventListener("DOMContentLoaded", initRating);
if (document.readyState !== "loading") initRating();
