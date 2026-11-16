/* Every call to the backend goes through here, so a 401 is handled once. */

/* What the server said went wrong, as a sentence.

   `detail` is a string for anything the app raises itself, but FastAPI's own
   request validation returns a list of objects. Passing that straight to
   `new Error()` produced "[object Object]" and threw the real reason away,
   which is the worst possible failure for a message whose entire job is to
   explain a failure. */
function detailText(payload, fallback) {
  const d = payload && payload.detail;
  if (!d) return fallback;
  if (typeof d === "string") return d;

  const one = (e) => {
    if (typeof e === "string") return e;
    if (!e || typeof e !== "object") return String(e);
    // FastAPI: {type, loc: ["body","session_id"], msg: "Field required"}
    const where = Array.isArray(e.loc) ? e.loc.slice(1).join(".") : "";
    const what = e.msg || e.message || e.type || JSON.stringify(e);
    return where ? `${where}: ${what}` : what;
  };

  const parts = (Array.isArray(d) ? d : [d]).map(one).filter(Boolean);
  return parts.length ? parts.join("; ") : fallback;
}

async function api(path, opts = {}) {
  const r = await fetch(API + path, { credentials: "same-origin", ...opts });
  if (r.status === 401) { showGate(); throw new Error("Sign in first."); }
  if (!r.ok) {
    let msg = r.statusText || `HTTP ${r.status}`;
    try { msg = detailText(await r.json(), msg); } catch {}
    // The code goes in the message: a 422 is the page sending something
    // wrong, a 500 is the server falling over, and knowing which saves a
    // round of guessing.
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
