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
  app.py              assembles the application: middleware and routers
  container.py        the long-lived objects (runtime, orchestrator, architect)
  config.py           every setting read from the environment
  core/               shared plumbing: db, errors, sse
  features/           one folder per feature, each self-contained
    auth/  admin/  interview/  teams/  runs/  workspace/  voice/  tools/  system/
  security/           cross-cutting: headers, trust, rate limiting
  runtimes/           how we talk to Hermes

frontend/           the page
  index.html          markup only
  styles/             one stylesheet per area, loaded in order
  js/core/            shared: state, dom, api, storage, theme, popover
  js/features/        one file per feature, mirroring the backend
  js/main.js          wiring — must load last

docs/               design notes and the project guide
scripts/            run and setup scripts
data/               sample company data for testing
teams/              what the app writes: one folder per team (not in git)
tests/              the full test suite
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
```

It starts its own server on a free port against a throwaway database, so it
will not touch your real teams.
