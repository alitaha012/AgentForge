// Give a team its own Telegram bot, from the Build page or the Telegram tab.
// The server does the work (see backend/features/channels/builder_bot.py):
// we ask it for a creation link, the owner taps Create in Telegram once, and
// we watch the team's Telegram status until the new bot shows up.

const TEAMBOT_POLL_MS = 3000;
const TEAMBOT_POLL_MAX = 100;     // about five minutes

function teamBotSettings() {
  // On a phone the drawer lives in the Team view, which is hidden while the
  // Chat view is showing: switch to it first, or the panel opens out of sight.
  const rp = $("right-pane"), sw = $("pane-right-btn");
  if (rp && sw && rp.offsetParent === null) sw.click();
  const d = $("drawer");
  if (d && !d.classList.contains("open") && typeof toggleDrawer === "function") toggleDrawer();
  const t = $("tab-builderbot");
  if (t) t.click();
}

function teamBotShow(card, text, actions = []) {
  card.innerHTML = `<p class="tb-text"></p><div class="row tb-actions"></div>`;
  card.querySelector(".tb-text").textContent = text;
  const row = card.querySelector(".tb-actions");
  actions.forEach(a => {
    const el = document.createElement(a.href ? "a" : "button");
    el.textContent = a.label;
    el.className = a.primary ? "primary" : "ghost";
    if (a.href) { el.href = a.href; el.target = "_blank"; el.rel = "noopener"; }
    else { el.type = "button"; el.onclick = a.run; }
    row.append(el);
  });
}

function teamBotWatch(teamId, card) {
  let tries = 0;
  const timer = setInterval(async () => {
    if (!card.isConnected || ++tries > TEAMBOT_POLL_MAX) { clearInterval(timer); return; }
    try {
      const d = await (await api(`/api/teams/${teamId}/telegram`)).json();
      if (d.configured && d.bot) {
        clearInterval(timer);
        teamBotShow(card, `Ready: @${d.bot} is this team's bot, and your chat is linked to it. Open it and send a task.`,
          [{ label: `Open @${d.bot}`, href: `https://t.me/${encodeURIComponent(d.bot)}`, primary: true }]);
        if (typeof syncTelegram === "function") syncTelegram();
      }
    } catch (e) { /* keep waiting */ }
  }, TEAMBOT_POLL_MS);
}

async function teamBotStart(teamId, card) {
  teamBotShow(card, "Preparing the bot…");
  let d;
  try {
    d = await (await api(`/api/teams/${teamId}/telegram/create-bot`, { method: "POST" })).json();
  } catch (e) {
    teamBotShow(card, e.message || "That did not work.", [{ label: "Try again", run: () => teamBotStart(teamId, card) }]);
    return;
  }
  const again = { label: "Try again", run: () => teamBotStart(teamId, card) };
  const settings = { label: "Open Builder bot settings", run: teamBotSettings };
  if (d.state === "already") {
    teamBotShow(card, `This team already has a Telegram bot: @${d.bot}.`,
      [{ label: `Open @${d.bot}`, href: `https://t.me/${encodeURIComponent(d.bot)}` }]);
  } else if (d.state === "no-bot") {
    teamBotShow(card, "To create bots for you I need the builder bot first. Connect one in Settings, link your chat to it, then try again.", [settings, again]);
  } else if (d.state === "no-chat") {
    teamBotShow(card, `Link your own Telegram chat to @${d.bot} first (Settings > Builder bot > Link a chat). That is how Telegram tells me it was you who confirmed.`, [settings, again]);
  } else if (d.state === "needs-mode") {
    teamBotShow(card, `Turn on Bot Management Mode for @${d.bot} in @BotFather, then try again.`, [again]);
  } else if (d.state === "ready" && String(d.url).startsWith("https://t.me/")) {
    teamBotShow(card, "Open Telegram, press Create, and confirm. You can change the bot's name there. This card updates when it is ready.",
      [{ label: "Open in Telegram", href: d.url, primary: true }]);
    teamBotWatch(teamId, card);
  } else {
    teamBotShow(card, "Something unexpected came back.", [again]);
  }
}

// After a team is created: ask in the chat.
function offerTeamBot(teamId, teamName) {
  const row = document.createElement("div");
  row.className = "msg";
  row.innerHTML = `<div class="who">system</div><div class="body"><div class="teambot"></div></div>`;
  $("chat").appendChild(row);
  const card = row.querySelector(".teambot");
  teamBotShow(card, `Do you want a Telegram bot just for ${teamName}, so you can give it tasks from its own chat?`, [
    { label: "Create Telegram bot", primary: true, run: () => teamBotStart(teamId, card) },
    { label: "Not now", run: () => teamBotShow(card, "Okay. You can do this any time in Settings > Telegram.") },
  ]);
  $("chat").scrollTop = $("chat").scrollHeight;
}

// The builder bot belongs to the account, so it can be set up from the Build
// page before any team exists.
(function () {
  const b = document.getElementById("btn-builderbot");
  if (b) b.onclick = teamBotSettings;
})();
