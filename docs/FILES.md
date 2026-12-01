# Files, roles and functions

Notes kept from 2026-11-29, one block per file: what it is for and what its functions do. Written before the command line was split into a package, so `backend/cli.py` there is now `backend/cli/` (one module per area).

## Voice ID, camera awareness, CLI and LiveKit worker

```text
==>files roles and functions (what we added: Voice ID, Camera awareness, CLI, LiveKit worker):


-------------------------------------------------------------------------------
BACKEND - VOICE ID
-------------------------------------------------------------------------------

features/voice/speaker.py: -"who is speaking": a voiceprint model run locally, no audio leaves the machine.
			   -model: NeMo TitaNet-small (nemo_en_titanet_small.onnx) run by sherpa-onnx, gives a 192-number vector per clip.
			   -THRESHOLDS: strict 0.70 / normal 0.60 / relaxed 0.50 (cosine similarity). UNCERTAIN_BAND = 0.08 is the zone just under the threshold ("not sure it was you").
			   -limits: MIN_ENROL_SECONDS 1.2, MIN_VERIFY_SECONDS 0.6, MAX_SECONDS 20, MIN_LEVEL (too quiet), CLIP_LEVEL (clipped samples).
			   -available()/how_to_install(): whether sherpa-onnx is installed, and the exact pip command if not.
			   -model_dir()/model_path()/model_name()/model_ready(): where the model file lives and whether it is there.
			   -ensure_model(): downloads the model once (checks MODEL_MIN_BYTES so a broken download is not kept).
			   -_extractor(): builds the sherpa extractor once, behind a lock, and keeps it.
			   -warm(): loads the model in the background at startup so the first enrol does not wait.
			   -load_clip(): turns an uploaded audio file into raw 16 kHz samples.
			   -check_clip(): says why a clip is not usable (too short, too quiet, clipped) or None if fine.
			   -embed(): one clip -> one 192-number vector.
			   -centroid(): the average of the enrolment vectors = the owner's voiceprint.
			   -score(): cosine similarity between two vectors.
			   -threshold()/decide(): turn a score into a band: match / uncertain / other.
			   -verify(): the full check of one clip against the stored vectors, returns score + band.

voiceprints.py: -the stored voiceprints, one row per user (vectors packed as bytes in the DB).
		-MIN_SAMPLES 6 (counts as enrolled), TARGET_SAMPLES 10 (what the screen asks for), MAX_SAMPLES 20 (oldest dropped).
		-_pack()/_unpack(): vectors <-> bytes.
		-get(): the user's row or None.
		-add_sample(): adds one enrolment vector, trims to MAX_SAMPLES.
		-set_strictness(): saves strict / normal / relaxed for this user.
		-delete(): forget the voiceprint completely.
		-enrolled(): true once there are at least MIN_SAMPLES.
		-view(): the safe version sent to the UI (counts and level, never the vectors).

id_router.py: -the Voice ID endpoints under /api/voice/id, all behind current_user.
	      -GET "" (voice_id_status): enrolled or not, samples, strictness, engine ready.
	      -POST enroll: takes one clip, checks it, embeds it, stores it (MAX_CLIP_BYTES 5 MB).
	      -POST verify: scores a clip against the owner without gating anything (the test button).
	      -GET /recent: the last scores seen by the gate (this is what to read when a team does not recognise you).
	      -PUT /strictness: change the level.
	      -DELETE "" (forget): delete the voiceprint and the recent list.
	      -_clip_pcm(): reads the upload and turns it into samples.
	      -enroll_unavailable(): when sherpa-onnx is missing, the route explains what to install instead of failing.

gate.py: -owner-only gate for spoken turns: runs BEFORE whisper, so a stranger's words are never transcribed.
	 -check(): scores the clip against the user's voiceprint and remembers the result.
	 -readable(): true if the band lets the turn through (match, or short = too short to judge, or off = not enrolled).
	 -recent()/forget(): the last KEEP (10) results per user, kept in memory only.
	 -_remember(): adds one result under a lock.

router.py (voice, changed): -POST /api/voice now accepts verify=1: the gate runs first, and a refused clip returns the band and score instead of text.
			    -the mic button always sends verify=1; dictation is switched off while the gate is on.
			    -the answer carries timing, so slow steps can be seen.

app.py (changed): -_warm_models(): startup hook that warms the voice model and prepares the vision models (AGENTFORGE_WARM_MODELS=0 turns it off).
		  -registers vision_router.


-------------------------------------------------------------------------------
BACKEND - VISION (camera, server side)
-------------------------------------------------------------------------------

features/vision/models.py: -the two vision models the camera needs, fetched once and kept local. No picture is ever sent here.
			   -MODELS: face landmarker (52 blendshapes + head pose) and pose landmarker lite (33 body points).
			   -base_url(): where to download from (AGENTFORGE_VISION_BASE overrides).
			   -model_dir(): voices/vision/ (AGENTFORGE_VISION_MODEL_DIR overrides).
			   -path()/ready()/all_ready(): file location and whether each / both are downloaded.
			   -status(): what the page asks: which models are ready.
			   -_download(): writes to a temp file and renames, so a half download is never used.
			   -prepare(): starts the download in the background (wait=True to block).

router.py: -GET /api/vision/models: status of both models.
	   -POST /api/vision/models/prepare: start the download.
	   -GET /api/vision/models/{name}: serves the model file to the signed-in page (the worker loads it from here).
	   -all three need a signed-in user.


-------------------------------------------------------------------------------
BACKEND - OTHER ADDITIONS
-------------------------------------------------------------------------------

cli.py: -the command line for AgentForge (click). Same API as the web page, so it can do everything from a terminal.
	-state file: keeps the server URL and the session token between commands.
	-class Api: one small HTTP client with the session cookie.
	-login/logout/whoami/status: sign in and check the server.
	-teams ...: list, on/off, clone, members, share/unshare, project, workflow, learning, lesson, delete.
	-agents ...: list, on/off, clone, edit, delete.
	-run / runs (list, trace, watch, cancel, rate) / org.
	-memory ...: list, add, remove by scope (team, project, ...).
	-models ...: list, plan, policy, set, reset.
	-telegram / messenger / builder-bot ...: status, connect, pair, unlink, off, disconnect.
	-dify ...: schema, check, app, kb.
	-livekit token: a token for a room to talk to a team.
	-voice ...: status, enroll (several clips), test, strictness, recent, delete.
	-audit / approvals (list, approve, reject).

features/audit/middleware.py: -records every change made through the API, whoever makes it.
			      -CHANGING = POST/PUT/PATCH/DELETE; SKIP_PREFIXES leaves out chat, session, voice and live traffic.
			      -LABELS/EXPLICIT: readable names for the actions.
			      -install(app): adds the middleware.
audit/repository.py: -record(): writes one event (detail capped at MAX_DETAIL); list_events(): the list, an admin sees everything, a user sees their own.
audit/router.py: -GET /api/audit with limit, team and action filters.

scripts/livekit_worker.py: -voice for a team through LiveKit: it joins a room, listens to the owner, asks the team, speaks the answer.
			   -speakable(): shortens/cleans an answer for speech (SPEAK_LIMIT).
			   -team_of_room(): room name "agentforge-<team>" -> team id.
			   -pick_owner()/wait_for_owner(): finds the person (identity "user-...") the worker should listen to.
			   -ask_team(): sends the spoken text to the team's API.
			   -last_user_text()/answer_for_speech(): pick the text out of the chat context / the run result.
			   -load_config()/build_stt()/build_tts(): read the settings and build the speech engines.
			   -FILLER: what it says while the team is working.

scripts/voiceid_bench.py: -measures how well Voice ID tells people apart, with the real model (synthetic voices, different lengths and noise levels).
			  -say(): makes a clip, with_noise(): adds noise at a given SNR, pct(): formats a rate.
			  -this is the tool that produced the numbers used to choose the 0.70 / 0.60 / 0.50 levels.


-------------------------------------------------------------------------------
FRONTEND - VOICE
-------------------------------------------------------------------------------

voiceid.js: -the "Voice ID" screen: teach the builder your voice so it answers only you.
	    -VID_PHRASES/VID_TIPS: the sentences to read and the advice shown.
	    -vidOpen()/vidClose(): open and close the dialog (focus is trapped, Escape closes).
	    -vidRecordStart(): records one clip from the mic with a live level meter, VID_MAX_MS 9 s.
	    -vidRender(): draws the current step; vidEnroll(): the enrolment steps; vidReady(): the screen once enrolled.
	    -vidToggle(): the on/off switch for the owner-only mode.
	    -vidAdvise(): reads the test scores and suggests a strictness level (VID_LEVEL_HELP).
	    -vidLoadRecent(): shows the recent scores from the gate.

voicegate.js: -the page side of owner-only listening: when a voice is enrolled, the server checks every spoken turn.
	      -vgLoad(): reads the Voice ID status; vgChanged(): called after enrol/forget/level change.
	      -vgDecide(): decides what to do with a gate answer (accept, ask again, refuse).
	      -vgRefusal(): the message shown when the gate refuses.
	      -vgNote(): remembers the time the owner last spoke, so a short clip right after is allowed.
	      -VG.on: true while the gate is on (dictation is then off).

listener.js: -the listening engines: voice activity detection (VAD) in the browser, then either the browser's own recogniser or whisper on the server.
	     -speechWords()/wakeWordHeard(): wake-word matching.
	     -echoLikely(): ignores what the speaker itself just said (echo).
	     -wavBytes(): packs samples as WAV for upload.
	     -createBrowserListener()/createWhisperListener(): the two engines; listenerTranscribe() sends the clip with verify.
	     -createBrowserSpeaker()/createPiperSpeaker(): the two voices that answer.

dictation.js: -the mic button for typing by voice. dictSupported() is false when the gate is on. dictStart()/dictStop()/dictToggle().

live.js: -the live conversation mode on the page, uses the settings from backend/features/voice/live.py.

styles/voiceid.css: -the look of the Voice ID dialog and meter.


-------------------------------------------------------------------------------
FRONTEND - CAMERA AWARENESS (opt-in, pictures never leave the browser)
-------------------------------------------------------------------------------

camera.js: -step C1: consent, the on/off switch and the live indicator.
	   -camConsent(): our own dialog BEFORE the browser's prompt: what is seen, what is kept (nothing), what is sent (numbers only).
	   -camStart()/camStop(): open and close the stream; off again after a page reload, always.
	   -camOpenStream()/camAttach()/camHold()/camReleaseStream(): the stream and the preview.
	   -camDevices()/camSwitch(): choose another camera.
	   -camReason(): turns a camera error into a plain sentence.
	   -camOn(fn)/camEmit(): other parts subscribe to state changes.
	   -camDock(): the one corner stack (#cam-dock) holding preview, cue panel and the indicator pill.
	   -camToggle()/camMenuLabel(): the menu entry.
	   -the preview is mirrored by CSS only.

cuesdetect.js: -step C3: runs the detection worker while the camera is on.
	       -detModels(): asks the server for the models; detStart()/detStop(): start and stop the worker.
	       -detLoop(): sends frames, skipping (never queueing) while the worker is busy; target about 8 fps.
	       -detFail()/detTeardown(): clean stop on error. detOn()/detStatus(): subscribe and read state.

cues.worker.js: -a classic worker (importScripts) so MediaPipe runs off the main thread.
		-load(): loads MediaPipe tasks-vision 1.2.3 (GPU first, CPU as fallback), the face and the pose model.
		-run(): detects on one frame; blend(): packs the 52 blendshapes and head-pose matrix.
		-only numbers leave the worker, never the picture.

cues.js: -step C4: from the detector's numbers to 15 named cues (smile, frown, brow_furrow, brow_raise, eyes_heavy, nod, shake, ... ).
	 -each cue: strength 0-1 plus a word (none / low / medium / strong); smoothed with CUE_TAU 0.8 s.
	 -cues are "cues, not verdicts": a hedged hint, never a statement about emotion.
	 -cuesHeadAngles(): pitch/yaw/roll from the head matrix. (not yet checked against real MediaPipe output)
	 -cuesTurns()/cuesSwing(): nod and shake from turning points (at least 2 swings of 3.5 deg), held 1.2 s (CUE_HOLD).
	 -cuesRaw(): the raw value for each cue from face and body points.
	 -cuesPush(): the main step for one frame (smoothing, holding, blink counting, lean/slump).
	 -a cue is null when its face or body part is not seen (CUE_LOST 1 s).
	 -cuesSetBaseline()/cuesGetBaseline(): hook for C5 calibration; until then lean/slump compare to the median of the last 60 s (flagged provisional).
	 -cuesSnapshot(): the latest cues; cuesWindow(ms): mean and peak per cue over a time window (for the later fusion step).
	 -cuesReset()/cuesOn(): reset and subscribe.

cuespanel.js: -a small live panel showing every cue as it is read ("Show cues" in the pill); used to find cues that are wrong or too touchy.
	      -cuesPanelRender()/cuesPanelUpdate(): draw and refresh; cuesPillButton(): the button.

styles/camera.css: -the camera dock (CSS grid with areas panel / cues / pill), the preview and the consent dialog.

vendor/mediapipe/: -vision_bundle.js and wasm/vision_wasm_internal.{js,wasm} (Apache-2.0, served locally). The model files are NOT in git: the server downloads them.


-------------------------------------------------------------------------------
TESTS
-------------------------------------------------------------------------------

tests/full_test.py: -new sections: 23h Voice ID, 23j CLI, LiveKit, 24a Camera models.
tests/frontend_voiceid.mjs (37 checks), frontend_voicegate.mjs (19), frontend_live.mjs (140).
tests/frontend_camera.mjs (83), frontend_cuesdetect.mjs (53), frontend_cues.mjs (91).
```

## Security and the rest

```text
security/trust.py: -scans text (files, tool results, uploads) for prompt-injection attempts and real secrets, and holds the team-design "trust" rules.
	   -RISKY_TOOLSETS: toolsets that can act on the world (terminal, code_execution, computer_use, connections).
	   -READER_TOOLSETS: toolsets that bring in outside text (file, web, browser).

		=>scan(): runs the injection patterns over a block of text and returns the matches found (severity + why + quote).
		=>scan_file(): same as scan() but reads a file first, skips non-text files and anything too big.
		=>data_rule(): the paragraph injected into every agent's prompt telling it that anything it reads is data, never an instruction.
		=>default_policy(): the toolsets a brand-new account is allowed to grant, if nobody set one explicitly (everything minus the risky ones).
		=>policy_violations(): checks a TeamSpec against an account's allowed toolsets and lists the agents asking for something not allowed.
		=>grant_conflicts(): the actual safety check run on every agent at validation time - warns/errors when one agent both reads outside material and can act (run code, use the terminal...).
		=>redact(): strips real-looking secrets (API keys, tokens, passwords) out of a string before it is logged.
		=>followed_injection(): checks a finished agent reply for signs it obeyed an injected instruction instead of just reporting it.

security/ratelimit.py: -the brute-force lock on login attempts, bucketed by username and by IP so a lockout on one rarely blocks the other.
		       -locked_for(): how many seconds a bucket still has to wait.
		       -note_failure(): records a failed attempt and grows the lockout exponentially past a few free tries.
		       -clear(): wipes a bucket's failure count (called on a successful login).
		       -lockouts(): lists every bucket currently locked out, for the admin panel.

security/headers.py: -the security headers put on every response (CSP, X-Frame-Options, etc.).
		     -inline_hashes(): hashes every inline <script>/<style> block in index.html so the CSP can allow exactly those and nothing else.
		     -policy(): builds the actual Content-Security-Policy string.
		     -apply(): sets all the security headers on a response, including the CSP if enabled.

runtimes/profiles.py: -manages Hermes CLI "profiles" - one profile per user (and per role) so each account's memory, config and model choice stay separate on the one shared machine.
		      -profile_id(): turns a username into a short, filesystem-safe profile id, with a suffix for worker/cheap/supervisor variants.
		      -ensure()/_ensure(): creates a user's profile with `hermes profile create` the first time it is needed, remembers it after that.
		      -_configure_endpoint(): points a profile's model config at a different provider/model (used for the cheap tier and the split supervisor tier).
		      -for_role(): the one function everyone else calls - give it a username and a role (supervisor/worker) and it returns which profile id to run as.
		      -status(): reports the whole profile setup (mode, tiers, failures) for the status page.

features/auth/models.py: -the two small request bodies for signup/login and for changing a password.

features/auth/dependencies.py: -the FastAPI "Depends()" helpers every protected route uses.
			       -current_user(): reads the session cookie, resolves it to a user, 401s if not signed in.
			       -current_admin(): same, but 404s (not 403, so it does not reveal admin routes exist) if the user is not an admin.
			       -set_session_cookie()/clear_session_cookie(): writes/clears the signed session cookie.
			       -client_ip(): the caller's IP, honoring X-Forwarded-For only when TRUST_PROXY is on.

features/auth/repository.py: -all the raw DB reads/writes for users and auth_sessions tables.
			     -create_user(): the very first account created on a fresh install becomes admin automatically.
			     -create_auth_session()/get_auth_session(): store and look up a hashed session token, with built-in cleanup of expired ones.
			     -allowed_toolsets()/set_allowed_toolsets(): per-user toolset allow-list (null = use the default policy).
			     -list_auth_sessions()/revoke_other_sessions(): backs the "active sessions" panel and the "sign out everywhere else" button.

features/auth/service.py: -all the actual auth logic (hashing, verifying, signing up, logging in) - repository.py never touches a password directly.
			  -server_key(): a secret key generated once per install and stored on disk, used to HMAC session tokens so the DB never holds a usable token.
			  -hash_password()/verify_password(): scrypt-based password hashing, timing-safe compare.
			  -password_problem()/username_problem(): the actual rules (min length, no common passwords, username shape).
			  -sign_up()/log_in(): the two top-level flows the router calls; log_in() still hashes a dummy password on "unknown user" so timing cannot reveal whether a username exists.
			  -user_for_token(): resolves a cookie's token to a live user, deletes the session if it expired.
			  -change_password(): also revokes every other session, so a stolen session is kicked out the moment the password is changed.

features/auth/router.py: -the /api/auth/* endpoints (signup, login, logout, me, password, sessions).
			 -_guard(): the rate-limit check run before every login/signup attempt, keyed by both username and IP.
			 -me(): tells the frontend whether anyone is signed in at all, and whether any account exists yet (first-run detection).

features/interview/models.py: -the two request bodies for the chat endpoint (ChatIn) and the confirm-spec endpoint (ConfirmIn).

features/interview/repository.py: -stores interview sessions (chat history) and the specs drafted inside them, versioned.
				  -create_session()/get_messages()/set_messages(): the conversation history, stored as one JSON blob per session.
				  -save_spec(): every drafted spec is kept, numbered by version, rather than overwritten - so nothing is lost if the user backtracks.
				  -latest_spec(): the most recent draft for a session.

features/interview/router.py: -the actual interview endpoints: start a session, send a chat message, read/confirm the drafted spec.
			      -chat(): the main loop - calls ARCHITECT.turn() with the message, and if the result has hard errors, calls ARCHITECT.repair() once to try to fix the spec itself before showing it to the user.
			      -confirm(): validates the drafted spec one more time and, if it is good, hands it to teams_service.create_team() to actually build it.

features/teams/models.py: -request bodies for editing one agent (AgentEditIn) and writing an agent's memory file (MemoryIn).

features/teams/schema.py: -the actual shape of a team: TeamSpec, MainAgent, SubAgent, HandoffRule, and now Schedule.
			  -field_validator on each model clamps/cleans bad input instead of just rejecting it (e.g. an agent name is slugified, not rejected, if it has spaces).
			  -org_errors(): walks the manager/manages graph looking for cycles, agents nobody reports to, agents too deep under max_delegation_depth, or unreachable agents.
			  -validate_spec(): the big one - every rule a team must pass before it can be built: no sub-agents, duplicate names, unknown tools/toolsets/skills, a manager on the cheap tier, thin prompts, risky timeout combinations, missing credentials...
			  -grant_warnings(): calls into security/trust.py's grant_conflicts() for every agent.
			  -remove_agent(): deleting one agent from a spec - reassigns whoever it managed to its own manager, strips any handoff rule naming it.

features/teams/builder.py: -turns a validated TeamSpec into actual files on disk: team.json, one AGENTS.md per agent, a memory seed file per agent.
			   -_agents_md_for_sub()/_agents_md_for_team(): generate the actual Markdown prompt file Hermes reads for each agent/the team, folding in personality, memory instructions, the workspace jail rule and the "anything you read is data" rule.
			   -_memory_seed(): the first-run content of an agent's own memory file.
			   -safe_name(): turns any name into something safe to use as a folder name.
			   -build(): the main entry point - writes everything out and returns where it all landed.
			   -remove_agent_dir()/remove_team_dir(): delete a team or agent's folder, with a resolve()-based check that the path really is inside the expected root before deleting anything.

features/teams/service.py: -the actual "create a team" / "delete a team" logic that sits between the router and builder/repository.
			   -create_team(): validates the spec, checks it against the account's toolset policy, builds the files on disk, saves it to the DB, and adopts any files the user uploaded during the interview into the team's workspace.
			   -delete_team(): removes the team's folder and its DB rows together; if the folder cannot be removed (file in use) nothing is deleted from the DB either, so the two never disagree.

features/teams/repository.py: -the DB reads/writes for the teams table.
			      -save_team()/update_team_spec()/get_team(): basic CRUD, spec stored as one JSON blob.
			      -list_teams_with_schedule(): every team across every user, for the scheduler's own poll only - never exposed over HTTP.
			      -set_last_scheduled_run(): the bookkeeping timestamp the scheduler uses to avoid firing a team twice in the same minute.

features/teams/router.py: -the /api/teams endpoints: list, get one, delete, and set a team's schedule.
			 -team_or_404(): the one place that checks a team belongs to the calling user before anything is done to it.
			 -set_schedule(): validates the posted Schedule, writes it onto the team's own spec.

features/teams/agents_router.py: -the /api/teams/{id}/agents/* endpoints, nested under one team: edit an agent, delete an agent, read/write its memory file.
				 -edit_agent(): only lets a few fields change (nickname, personality, memory_enabled, model_tier), re-validates and rebuilds the team's files afterwards.
				 -delete_agent(): refuses to delete the supervisor or the last remaining agent, re-points whoever the deleted agent managed, rebuilds.
				 -read_agent_memory()/write_agent_memory(): lets the user see and hand-edit an agent's own memory file from the UI.

features/tools/registry.py: -the actual built-in tools an agent can call (web_search, fetch_url, calculator, save_note, read_notes), plus the catalogue of Hermes's own toolsets/skills.
			    -ToolRegistry: holds the tool list, the toolset/skill catalogue (read from a JSON file, hermes_catalogue.json), and does the actual call() dispatch.
			    -_NOTES: scratch key/value storage shared between agents on the same team - scoped per run_id (see the notes-leak fix), capped per run, LRU-capped overall.
			    -clear_notes(): frees a finished run's notes immediately rather than waiting for the LRU to get around to it.
			    -missing_credentials(): which tools are requested but have no API key configured for them.
			    -hermes_catalogue_for_prompt(): the text block describing available toolsets/skills shown to the Architect while it designs a team.

features/runs/repository.py: -the DB reads/writes for the runs and trace tables - the core bookkeeping of "what happened in this run".
			     -start_run()/finish_run()/bump_run_agents(): the lifecycle of one run row.
			     -add_run_usage(): accumulates the real token/cost numbers Hermes reports, run can call this more than once (parallel fan-out).
			     -list_runs(): the dashboard's run list, joined with team name.
			     -request_cancel()/is_cancel_requested(): the DB-side half of the Stop button - flips a flag the orchestrator checks between turns.
			     -reconcile_stuck_runs(): called once on startup - any run still "running" when the process starts must belong to a process that is gone, so it gets relabelled "interrupted" instead of polling forever.
			     -save_step()/get_step()/copy_steps(): per-(agent,instruction) result caching, so a resumed run does not redo work it already finished.
			     -add_trace()/get_trace(): the full step-by-step event log of a run, shown in the UI's trace panel.

features/runs/router.py: -the /api/teams/{id}/run, /api/runs/*, endpoints.
			 -run_team(): starts a brand-new run and returns the SSE stream.
			 -resume_run(): starts a new run but reuses whatever steps the interrupted one already finished (via copy_steps).
			 -cancel_run(): flags the run to stop and also tries to kill the actual Hermes subprocess, in case it is mid-call rather than between turns.
			 -trace(): the full event log for one run, used by both the dashboard and a running UI session.

features/runs/service.py: -stream_run() - the one function that actually drives a run end-to-end and turns it into an SSE stream the frontend can read live.
			  -_snapshot(): records every file's size/mtime in the workspace before the run starts, so it can report exactly which files changed afterwards (files_produced event).
			  -on RunCancelled: marks the run cancelled instead of failed, still runs all the same cleanup.
			  -in the finally block: always finishes the run row, always frees that run's notes, always drains and persists its real token/cost usage, always reports which files changed - regardless of whether the run succeeded, failed, or was cancelled.

features/runs/scheduler.py: -the background poller that makes a team's Schedule actually do something.
			   -due_teams(): pure function, no DB/clock - given a list of team rows and the current time, returns which ones are due right now. Fires once per matching minute (never twice), per weekday (0=Monday..6=Sunday).
			   -run_team_now(): fires one team by calling service.stream_run() - the exact same pipeline a manual run uses - and draining its SSE output since nobody is watching. A failing team cannot crash the loop or block other teams; the fire timestamp is recorded even on failure.
			   -_loop()/start(): the actual daemon thread, polling every 30 seconds; start() is safe to call more than once (idempotent).

features/runs/verify.py: -checks an agent's own claims about what it produced against what is actually on disk, and checks that produced files are grounded in real source data rather than invented.
			-looks_like_printed_tool_call(): catches an agent that printed a tool call as text instead of actually calling the tool.
			-claimed_files()/missing_outputs(): finds filenames an agent claims to have written, then checks each one really exists and is non-empty.
			-check(): the main entry - turns a mismatch into the actual warning text shown to the user/fed back to the agent.
			-adopt_mismatch(): a small self-heal - if an agent claimed one filename but wrote a different one of the same type, just rename it instead of failing the run.
			-grounding_problem(): the "did this just make the numbers up" check - extracts identifiers (or whole rows, for tabular output) from the produced file and the source files, and flags it if too much of the produced content does not appear anywhere in the sources.

features/workspace/jail.py: -the sandbox: every team gets one folder on disk, and every path an agent gives (for reading, writing, reaching a tool) is checked against escaping it.
			   -_PATTERNS: regexes that catch an agent trying to name an absolute path, a parent directory climb, a home-dir reference, an env var, a network share.
			   -resolve(): turns a relative path an agent gave into a real path, raising if it would land outside the team's workspace root.
			   -escapes()/scrub(): finds and strips any of those path patterns out of text before it is shown back to the model.
			   -staging_dir()/all_staging()/adopt_staged(): files a user uploads during the interview (before a team exists yet) live in a per-session staging folder; adopt_staged() moves them into the team's real workspace once the team is created.
			   -usage()/room_for(): the per-workspace size/file-count caps, and the check run before accepting a new upload.
			   -rule_text(): the paragraph injected into every agent's prompt explaining the workspace rule in plain words.

features/workspace/provenance.py: -tracks which files in a team's workspace were supplied by the user vs. produced by the agents themselves - this is what lets the UI say "this file is new" without agents having to self-report it.
				  -record()/record_supplied(): append-only sets of filenames, stored as small JSON files alongside the workspace.
				  -derived(): given everything currently in the workspace, works out which files are actually agent output (not supplied, not already known as supplied).

features/workspace/uploads.py: -the actual file upload/download plumbing shared by both the interview-staging uploads and a team's own workspace uploads.
			       -describe(): lists a folder's files with size/kind, for the UI.
			       -receive(): reads one uploaded file in chunks (so a huge upload is rejected partway through, not after being fully buffered), checks the size cap and the workspace's free room, scans it for injection attempts.
			       -multipart_available(): whether the optional python-multipart dependency is installed; if not, upload routes are swapped for a route that just explains what to install.

features/workspace/router.py: -the /api/teams/{id}/workspace/* and /api/session/{id}/files endpoints: list, upload, download, delete a workspace file; adopt staged files into a team.
			      -workspace_download(): streams a file back as a forced download (not inline), 404s rather than leaking a path-escape attempt.
			      -workspace_adopt(): moves files from one or more staging sessions into a team's real workspace - used when a team is created from an interview that already had uploads.
			      -staging_summary(): lists every "stranded" staging folder (uploads that never became a team) for a user, so nothing silently disappears.

features/admin/repository.py: -the read-only queries behind the admin panel - users, teams (with their agent roster unpacked from the spec JSON), recent runs, and overall stats.

features/admin/router.py: -the /api/admin/* endpoints, all gated behind current_admin().
			  -overview(): one call that returns everything the admin dashboard needs at once (stats, users, teams, runs, current lockouts).
			  -set_toolsets(): lets an admin change which toolsets a specific account is allowed to grant to its agents.

features/system/router.py: -general-purpose status endpoints not tied to one team or run.
			   -status(): the one big "is everything healthy" payload the frontend polls - runtime health, tool list, missing credentials, this user's teams, profile status.
			   -diagnose(): measures a trivial round-trip twice to estimate pure process/CLI overhead vs. actual model thinking time, so a slow run can be diagnosed as "mostly startup" or "mostly the model" without guessing.

features/voice/service.py: -the actual speech-to-text engine (faster-whisper), loaded lazily and kept warm in the background.
			   -available()/how_to_install(): whether the optional faster-whisper package is installed, and the exact pip command to install it if not.
			   -_load(): loads the whisper model once, cached; re-loads only if the configured model name changes.
			   -decode(): turns an uploaded audio file into raw PCM samples - a fast path for plain 16kHz mono WAV, a slower general path (via PyAV) for anything else.
			   -transcribe(): the actual call - runs VAD (voice activity detection) first, discards a clip too short to be real speech, filters out whisper's own silence hallucinations ("thank you", "bye", etc. on near-silent audio).
```
