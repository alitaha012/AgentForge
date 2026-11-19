/* Values the whole interface shares. */

const API = location.origin;

let authMode = "login";

let sessionId = null, spec = null, issues = [], mode = "build", activeTeam = null, busy = false;

let lastRunId = null, runFailed = false;

let progress = null, built = null, justFilled = [], runSpec = null;

/* The second model, when one is configured. {enabled, model, provider}.
   Filled from /api/status; the agent editor only offers a choice of model
   when there is actually a second one to choose. */
let cheapTier = { enabled: false };

const SLOTS = ["outcome","deliverable","steps","sources","trigger","limits","success"];
