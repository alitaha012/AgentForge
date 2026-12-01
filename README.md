# AgentForge

Describe the work in plain words. AgentForge interviews you, designs a team of
agents for it, writes them to disk, and runs them — on your own machine, with
your own Hermes install.

## Running it

```powershell
# Windows
.\run.ps1
```

```bash
# macOS / Linux
./run.sh
```

Then open <http://127.0.0.1:8000>. The first account created is the admin.

To start it by hand:

```
python -m venv .venv
.venv\Scripts\pip.exe install -r requirements.txt
.venv\Scripts\python.exe -m uvicorn backend.app:app --port 8000
```

To run it in Docker, or next to a self-hosted Dify, see `docs/DEPLOY.md`;
the Dify demonstration is in `docs/DIFY-DEMO.md`.

Dictation is optional and installed separately:
`pip install -r requirements/voice.txt`.

## How the project is laid out

```
backend/            the API
  app.py              creates the FastAPI app: middleware, routers, startup (warms the voice model)
  main.py             entry point (uvicorn)
  cli/                command line, one module per area: teams, agents, runs, voice, camera...
  config.py           every setting, read from the environment / .env
  container.py        wires the one global Runtime -> Orchestrator -> Architect
  core/               shared plumbing
    db.py               the SQLite connection and schema
    errors.py           shared exception types
    sse.py              server-sent events
  features/           one folder per feature, each self-contained
    auth/               sign-in, sessions, users
    admin/              user and system administration
    audit/              records every change made through the API
    interview/          the Architect: turns a conversation into a team
    teams/              teams, agents, builder, access rules, webhooks
    runs/               orchestrator, approvals, limits, retries, schedules,
                        verification, delivery, feedback, run comparison
    workspace/          a team's files: jail, uploads, provenance
    tools/              tool registry and the Hermes tool catalogue
    models/             model catalogue and per-agent model routing
    knowledge/          team documents: extract, chunk, search
    memory/             notes a team keeps between runs, and shared scopes
    mcp/                connectors: MCP client, Dify apps and knowledge bases
    evals/              saved team tests: criteria, runner, schedule
    channels/           Telegram, Messenger, LiveKit, Dify tool, Builder bot
    voice/              speech in and out
      router.py           POST /api/voice (dictation, optional owner gate)
      service.py          whisper transcription
      tts.py  live.py     speech out, live conversation
      speaker.py          local voiceprint model (TitaNet via sherpa-onnx)
      voiceprints.py      stored voiceprints, one per user
      id_router.py        Voice ID: enrol, check, recent scores
      gate.py             owner-only gate for spoken turns
    vision/             camera awareness, server side: model files only,
                        no picture ever reaches the server
    system/             status and health
  security/           cross-cutting: headers (CSP), trust, rate limiting
  runtimes/           how we talk to Hermes: hermes.py, profiles.py

frontend/           the page
  index.html          the app shell; its script tags define the load order
  styles/             one stylesheet per area (incl. voiceid.css, camera.css)
  js/core/            shared: state, dom, api, storage, theme, popover, modes, split, ui
  js/features/        one file per UI concern, mirroring the backend
    voice:              voice, dictation, listener, live, voiceid, voicegate
    camera:             camera (consent, switch, indicator), cuesdetect (runs the
                        worker), cues.worker (MediaPipe), cues (cue extractor),
                        cuespanel (live cue panel), camguard (dark, blocked, low battery);
                        guide: docs/CAMERA.md
    the rest:           account, admin, agents, auth, chat, connectors, dashboard,
                        drawer, figures, interview, knowledge, limits, memory,
                        office3d, rating, runs, studio, system, teambot,
                        teammap, teams, trace, workspace
  js/main.js          wiring; must load last
  vendor/             third-party code, served locally
    three/              3D office
    vad/                voice activity detection
    mediapipe/          face and body landmarks (models are fetched, not in git)

requirements/       base.txt, voice.txt (whisper, optional), livekit.txt (voice worker)
docs/               DESIGN, MODELS, MOVING, DEPLOY, INTEGRATIONS, DIFY-*,
                    VOICE-ID-PLAN, auth-review, and the project guide
scripts/            run and setup scripts, demo_team, dify_demo,
                    livekit_worker, voiceid_bench
data/               sample company data for testing
teams/              what the app writes: one folder per team (not in git)
voices/             voiceprints and downloaded vision models (not in git)
tests/              full_test.py (numbered sections) and frontend_*.mjs
```

### A feature folder

Each one holds the same four kinds of file, and only what that feature needs:

| file | what it holds |
|---|---|
| `router.py` | the HTTP endpoints |
| `service.py` | the work that is neither a route nor a query |
| `repository.py` | this feature's database queries |
| `models.py` | the request bodies |

Features talk to each other through those modules, never through each
other's internals. `backend/core/db.py` owns the one connection they share.

### The frontend's load order

The scripts are classic scripts, not modules, and they are listed in
`index.html` in dependency order: `core/` first, then the features, then
`main.js`. Everything above `main.js` is declarations; `main.js` is the only
file that runs anything at load. Moving a declaration between feature files
is safe; moving something into `main.js` or out of it is not.

## Where things are kept

- **Agents** live in `teams/<user>/<team>/agents/<agent>/AGENTS.md`, each with
  its own `memory.md`.
- **A team's files** live in `teams/<user>/<team>/workspace/`. Agents cannot
  reach anything outside it — not the rest of the disk, and not another
  user's team.
- **The database** is `backend/agentforge.db` (SQLite). Set `AGENTFORGE_DB`
  to move it.

## Testing

```
python tests/full_test.py
node tests/frontend_camera.mjs      # one frontend test file
python tests/run_all.py            # every frontend and small Python test; add --full for tests/full_test.py
```

It starts its own server on a free port against a throwaway database, so it
will not touch your real teams.
