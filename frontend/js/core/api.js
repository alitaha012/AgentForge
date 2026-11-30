function detailText(payload, fallback) {
  const d = payload && payload.detail;
  if (!d) return fallback;
  if (typeof d === "string") return d;

  const one = (e) => {
    if (typeof e === "string") return e;
    if (!e || typeof e !== "object") return String(e);

    const where = Array.isArray(e.loc) ? e.loc.slice(1).join(".") : "";
    const what = e.msg || e.message || e.type || JSON.stringify(e);
    return where ? `${where}: ${what}` : what;
  };

  const parts = (Array.isArray(d) ? d : [d]).map(one).filter(Boolean);
  return parts.length ? parts.join("; ") : fallback;
}

// Extension points for features that add to a request or read its answer without
// touching every caller (camera awareness uses them). A "before" hook gets
// (path, opts) and may return new opts; an "after" hook gets (path, opts, response).
// A hook that throws is ignored: it must never break a request.
const API_HOOKS = { before: [], after: [] };

async function api(path, opts = {}) {
  for (const h of API_HOOKS.before) { try { opts = h(path, opts) || opts; } catch { /* a hook must not break a request */ } }
  const r = await fetch(API + path, { credentials: "same-origin", ...opts });
  if (r.ok) for (const h of API_HOOKS.after) { try { h(path, opts, r); } catch { /* ignored */ } }
  if (r.status === 401) { showGate(); throw new Error("Sign in first."); }
  if (!r.ok) {
    let msg = r.statusText || `HTTP ${r.status}`;
    try { msg = detailText(await r.json(), msg); } catch {}


    const err = new Error(`${msg} (${r.status})`);
    err.status = r.status;
    err.path = path;
    throw err;
  }
  return r;
}

const jpost = (path, body) => api(path, {
  method: "POST", headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body || {}),
}).then(r => r.json());

const jpatch = (path, body) => api(path, {
  method: "PATCH", headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body || {}),
}).then(r => r.json());
