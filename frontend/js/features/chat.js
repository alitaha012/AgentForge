/* ---------------------------------------------------------------- chat ui */
function bubble(who, text, cls = "") {
  const d = document.createElement("div");
  d.className = "msg " + cls;
  d.innerHTML = `<div class="who">${esc(who)}</div><div class="body">${esc(text)}</div>`;
  $("chat").appendChild(d);
  $("chat").scrollTop = $("chat").scrollHeight;
  return d.querySelector(".body");
}

function failedSend(text, err) {
  const row = bubble("system",
    (err && err.message) || "That did not reach the server.");
  const again = document.createElement("button");
  again.className = "ghost"; again.textContent = "Try again";
  again.style.marginLeft = "8px";
  again.onclick = () => {
    again.disabled = true;
    $("input").value = text;
    $("composer").requestSubmit();
  };
  row.appendChild(again);
}
