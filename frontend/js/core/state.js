const API = location.origin;

let authMode = "login";

let sessionId = null, spec = null, issues = [], mode = "build", activeTeam = null, busy = false;

let lastRunId = null, runFailed = false;

let progress = null, built = null, justFilled = [], runSpec = null;


let cheapTier = { enabled: false };

const SLOTS = ["outcome","deliverable","steps","sources","trigger","limits","success"];
