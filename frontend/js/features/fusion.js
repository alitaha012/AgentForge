// Camera awareness C7: the camera cues and the voice numbers of one spoken turn
// become one short, hedged line the agent can be given as context (C8).
//
// This is "late" fusion: each side has already made its own plain-word reading
// (cues.js for the body and face, prosody for the voice), and they are only
// combined here, by simple rules that can be read and tested. Rules:
//   - weak readings (none, low) are dropped; a quiet turn gives no line at all;
//   - without a calibration, face and posture cues must be strong to count,
//     because they are compared with an average face, not with this person;
//   - not enough camera readings in the window means no camera part;
//   - cues that contradict each other (smile and frown, nod and shake, leaning
//     in and back) are not averaged away: they are reported as mixed;
//   - at most four items, strongest first, and the line has a length limit;
//   - the line says what the body and voice did, never what the person feels,
//     and always says it is only a hint.
// Pure functions: no page, network or storage, so it is the same in the tests.

const FUSE_WINDOW_MS = 6000;       // the last few seconds before the turn ended
const FUSE_MIN_FRAMES = 12;        // about 1.5 s of readings with a face
const FUSE_MAX_ITEMS = 4;
const FUSE_MAX_CHARS = 260;
const FUSE_RANK = { medium: 1, strong: 2 };

const FUSE_FACE_WORDS = {
  smile: "smiling", frown: "mouth turned down", brow_furrow: "eyebrows drawn together", brow_raise: "eyebrows raised",
  eyes_heavy: "eyes heavy or closing", looking_away: "looking away from the screen", looking_down: "looking down",
  head_tilt: "head tilted", head_nod: "nodding", head_shake: "shaking the head", lean_in: "leaning in",
  lean_back: "leaning back", slump: "slumped", hand_to_face: "a hand near the face", fidget: "fidgeting",
};
const FUSE_VOICE_WORDS = {
  level_db: { louder: "speaking louder than usual", quieter: "speaking quieter than usual" },
  pace: { faster: "speaking faster than usual", slower: "speaking slower than usual" },
  pause_share: { "more pauses": "pausing more than usual", "fewer pauses": "pausing less than usual" },
  pitch_spread_st: { livelier: "voice more varied than usual", flatter: "voice flatter than usual" },
};
// pairs that cannot both be true at once
const FUSE_CLASH = [["smile", "frown"], ["head_nod", "head_shake"], ["lean_in", "lean_back"]];
// these need the person's own calibration before a medium reading is trusted
const FUSE_NEEDS_BASELINE = new Set(["smile", "frown", "brow_furrow", "brow_raise", "looking_away", "looking_down", "head_tilt", "lean_in", "lean_back", "slump"]);

function fuseItems(win, prosody, calibrated) {
  const items = [];
  for (const [name, c] of Object.entries(win || {})) {
    if (!c || !FUSE_FACE_WORDS[name]) continue;
    // A camera below eye level makes everyone look "down" at the screen, so that
    // cue is only trusted once the person's own rest is known.
    if (!calibrated && name === "looking_down") continue;
    const need = !calibrated && FUSE_NEEDS_BASELINE.has(name) ? "strong" : "medium";
    if ((FUSE_RANK[c.level] || 0) < FUSE_RANK[need]) continue;
    items.push({ src: "camera", key: name, text: FUSE_FACE_WORDS[name], level: c.level });
  }
  const vc = prosody && prosody.compared && prosody.cues;
  if (vc) for (const [k, c] of Object.entries(vc)) {
    if (!c || !c.dir || (FUSE_RANK[c.level] || 0) < 1) continue;
    const text = FUSE_VOICE_WORDS[k] && FUSE_VOICE_WORDS[k][c.dir];
    if (text) items.push({ src: "voice", key: k, dir: c.dir, text, level: c.level });
  }
  return items;
}

// win: cuesWindow(...) result; frames: {frames, face}; prosody: the /api/voice "prosody" object or null.
function fuse({ win, frames, prosody, calibrated }) {
  const cameraOk = !!(win && frames && frames.face >= FUSE_MIN_FRAMES);
  let items = fuseItems(cameraOk ? win : null, prosody, !!calibrated);
  // contradictions are said, not averaged away
  const mixed = [], mixedPairs = [];
  for (const [a, b] of FUSE_CLASH) {
    if (items.some(i => i.key === a) && items.some(i => i.key === b)) {
      mixed.push(FUSE_FACE_WORDS[a] + " and " + FUSE_FACE_WORDS[b]); mixedPairs.push([a, b]);
      items = items.filter(i => i.key !== a && i.key !== b);
    }
  }
  items.sort((x, y) => (FUSE_RANK[y.level] - FUSE_RANK[x.level]) || (x.src === y.src ? 0 : x.src === "camera" ? -1 : 1));
  items = items.slice(0, FUSE_MAX_ITEMS);
  const sources = [...new Set(items.map(i => i.src))];
  const out = { empty: !items.length && !mixed.length, items, mixed, mixedPairs, sources, confidence: sources.length > 1 ? "some" : "low", line: "" };
  if (out.empty) return out;
  const parts = items.map(i => i.text + (i.level === "strong" ? " (strong)" : " (medium)"));
  if (mixed.length) parts.push("mixed signals: " + mixed.join("; "));
  const from = sources.length > 1 ? "the camera and the voice" : sources[0] === "voice" ? "the voice" : "the camera";
  let line = "Observed while speaking (a hint from " + from + "): " + parts.join(", ") + ". " +
    (out.confidence === "low" ? "Low confidence" : "Some confidence") + "; ask, do not assume.";
  if (line.length > FUSE_MAX_CHARS) {
    while (parts.length > 1 && line.length > FUSE_MAX_CHARS) {
      parts.pop();
      line = "Observed while speaking (a hint from " + from + "): " + parts.join(", ") + ". Low confidence; ask, do not assume.";
    }
  }
  out.line = line;
  return out;
}

// The line for the turn that just ended, from the live cues and this turn's voice numbers.
function fuseNow(prosody, ms) {
  if (typeof cuesWindow !== "function") return fuse({ win: null, frames: null, prosody, calibrated: false });
  const w = ms || FUSE_WINDOW_MS;
  return fuse({ win: cuesWindow(w), frames: typeof cuesCount === "function" ? cuesCount(w) : null, prosody, calibrated: !!(typeof CUES !== "undefined" && CUES.baseline) });
}
