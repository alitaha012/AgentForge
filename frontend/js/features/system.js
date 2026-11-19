/* ---------------------------------------------------------------- status */
async function loadStatus() {
  try {
    const s = await (await api("/api/status")).json();
    if (s.username) $("whoami").textContent = s.username;
    rememberAccount(s.username); renderAccountMenu();
    $("tab-admin").style.display = s.is_admin ? "" : "none";
    if (s.is_admin && mode === "admin") { /* refreshed by its own loader */ }
    const rt = s.runtime;
    $("d-rt").className = "dot " + (rt.ok ? "ok" : "bad");
    const pace = rt.median_call_ms
      ? ` · ${(rt.median_call_ms / 1000).toFixed(1)}s a turn` : "";
    $("t-rt").textContent = rt.ok
      ? `Hermes: ${rt.runtime}${rt.models?.length ? " · " + rt.models[0] : ""}${pace}`
      : (rt.last_error ? `Hermes failing` : `Hermes unreachable`);
    $("t-rt").title = rt.last_error || rt.error || "";
    $("d-or").className = "dot " + (s.orchestrator.ok ? "ok" : "bad");
    $("t-or").textContent = `manager: ${s.orchestrator.name}`;
    cheapTier = (s.profiles && s.profiles.cheap_tier) || { enabled: false };
    fillTeams(s.teams || []);
  } catch { $("t-rt").textContent = "backend unreachable"; }
}
