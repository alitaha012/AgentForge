# Deploying AgentForge

Two ways: with Docker (below) or straight from source (see the README, `run.ps1` / `run.sh`).

> The Dockerfile and compose files were written and syntax-checked, but not built in the environment where they were produced (no Docker there). The first `docker compose up --build` on your machine is their first real run.

## With Docker

Needs Docker with Compose v2.

```
docker compose up -d --build
```

Open <http://localhost:8000>. The first account created is the admin. Your data lives in the `agentforge-data` volume (`/data` in the container): the database, every team's folders and files, and the server's secret key (`/data/secrets`). Back that volume up; losing the secret key makes stored connector keys and tokens unreadable.

### Which model runtime

Hermes, the program the agents run on, is not inside the image. Choose with `HERMES_TRANSPORT` (put it in a `.env` file next to `docker-compose.yml`):

| Value | Meaning |
|---|---|
| `mock` (default) | An offline stand-in that spends nothing. Good for a first look and for demos of the interface. |
| `http` | A Hermes or other OpenAI-compatible endpoint. Set `HERMES_BASE_URL` (default `http://host.docker.internal:1234`, i.e. a server on the machine running Docker), `HERMES_MODEL`, `HERMES_API_KEY`. |
| `cli` | Needs the `hermes` program inside the container; the image does not include it. Run AgentForge from source on the machine that has Hermes instead. |

Per-role models, local models (Ollama, LM Studio) and cost settings are described in `docs/MODELS.md` and `.env.example`; the same variables work in the compose file's environment.

### Settings you will likely change

| Variable | Default | Use |
|---|---|---|
| `AGENTFORGE_PORT` | 8000 | Port on the host. |
| `AGENTFORGE_ORIGIN` | `http://localhost:8000,http://127.0.0.1:8000` | The address(es) people type in the browser (comma-separated), so sign-in and cross-site checks work. |
| `AGENTFORGE_COOKIE_SECURE` | 0 | Set to 1 when served over HTTPS. |
| `AGENTFORGE_MCP_ALLOW_PRIVATE` | 1 in the compose file | Lets connectors reach a Dify or tool server on a private network. Set 0 if you only use public servers. |
| `AGENTFORGE_TELEGRAM` | 0 | Set 1 and add a bot token in the app to use Telegram. |

For a public server put a reverse proxy with HTTPS in front, set `AGENTFORGE_COOKIE_SECURE=1`, `AGENTFORGE_TRUST_PROXY=1` (so rate limits see real client addresses) and `AGENTFORGE_ORIGIN` to the public address.

### Update, back up, stop

```
git pull && docker compose up -d --build        # update
docker run --rm -v agentforge_agentforge-data:/data -v "$PWD":/out alpine tar czf /out/agentforge-backup.tgz /data   # back up
docker compose down                              # stop (data stays in the volume)
```

(The volume is named `<folder>_agentforge-data`; check with `docker volume ls`.)

## Together with a self-hosted Dify

Dify is installed from its own repository; AgentForge only needs to be able to reach it and be reached by it.

1. Start Dify as its documentation describes: from the `docker` folder of the Dify source, `cp .env.example .env`, then `docker compose up -d`. It needs Docker Compose 2.24 or later, and the documentation lists 2 CPU cores and 4 GB of RAM as the minimum. Open `http://localhost/install` to create the admin account ([Dify: Docker Compose](https://docs.dify.ai/en/self-host/deploy/quick-start/docker-compose.md)). Add a model provider in Dify's settings.
2. Start AgentForge on the same Docker network:

   ```
   docker compose -f docker-compose.yml -f deploy/docker-compose.dify.yml up -d --build
   ```

   Dify's network is `docker_default` unless you named the project differently (`docker network ls`); if so, set `DIFY_NETWORK`.
3. Addresses to use:

   | From | To | Address |
   |---|---|---|
   | AgentForge connectors (Dify app, knowledge base) | Dify's API | `http://nginx/v1` |
   | Dify's custom tool for a team | AgentForge | `http://agentforge:8000` |
   | Your browser | Dify / AgentForge | `http://localhost` / `http://localhost:8000` |

   If you run AgentForge from source instead of Docker, use `http://localhost/v1` for Dify's API and, in the schema Dify imports, `http://host.docker.internal:8000` for AgentForge.

The demonstration steps are in `docs/DIFY-DEMO.md`.

## LiveKit voice

Run the LiveKit server and the worker as described in `docs/INTEGRATIONS.md` (a worker serves one team). They are not part of the compose file because a LiveKit server needs UDP ports and, in production, a public address and TLS.
