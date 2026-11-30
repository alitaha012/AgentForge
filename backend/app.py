from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .config import ALLOW_ORIGINS, FRONTEND_DIR
from .features.admin.router import router as admin_router
from .features.audit import middleware as audit_middleware
from .features.audit.router import router as audit_router
from .features.auth.router import router as auth_router
from .features.interview.router import router as interview_router
from .features.mcp.router import router as mcp_router
from .features.models.router import router as models_router
from .features.channels.router import router as channels_router
from .features.channels.livekit_router import router as livekit_router
from .features.channels.router_messenger import router as messenger_hook_router, mgmt as messenger_router
from .features.channels import telegram as telegram_channel
from .features.channels import builder_bot as builder_bot_channel
from .features.channels.builder_router import router as builder_bot_router
from .features.memory.router import router as memory_router
from .features.knowledge.router import router as knowledge_router
from .features.runs import repository as runs_repository
from .features.runs import scheduler as runs_scheduler
from .features.runs.router import router as runs_router
from .features.system.router import router as system_router
from .features.teams.agents_router import router as agents_router
from .features.teams.router import router as teams_router
from .features.teams.webhook_router import router as webhook_router
from .features.voice.router import router as voice_router
from .features.voice.id_router import router as voice_id_router
from .features.vision.router import router as vision_router
from .features.workspace.router import router as workspace_router
from .security import headers


INDEX = FRONTEND_DIR / "index.html"


def create_app() -> FastAPI:
    app = FastAPI(title="AgentForge", version="0.3")

    @app.on_event("startup")
    def _warm_models() -> None:
        # The first model call after a start loads the model, and a local one
        # can take a minute. Do that now, in the background, so the first
        # message you send or say is not the one that pays for it.
        import os
        import threading
        if os.getenv("AGENTFORGE_WARM_MODELS", "1") != "1":
            return

        def go() -> None:
            try:
                from .container import RUNTIME
                if getattr(RUNTIME, "name", "") != "mock":
                    RUNTIME.probe()
            except Exception:
                pass
            try:
                from .features.voice import speaker
                if speaker.available() and speaker.model_ready():
                    speaker.warm()
            except Exception:
                pass
        threading.Thread(target=go, name="warm-models", daemon=True).start()

    @app.on_event("startup")
    def _reconcile_runs() -> None:
        # A run still marked "running" at process start means the process
        # that was driving it is gone (crash, restart, deploy) -- without
        # this it would poll as "running" in the dashboard forever.
        runs_repository.reconcile_stuck_runs()

    @app.on_event("startup")
    def _start_scheduler() -> None:
        # Teams whose spec says "run me every morning" (or whatever cadence)
        # need something to actually act on that -- this background poll
        # loop is it.
        runs_scheduler.start()
        telegram_channel.start()

    @app.middleware("http")
    async def _security_headers(request: Request, call_next):
        response = await call_next(request)
        for k, v in headers.HEADERS.items():
            response.headers.setdefault(k, v)
        if "text/html" in response.headers.get("content-type", ""):
        builder_bot_channel.start()
            headers.apply(response, INDEX)
        return response


    audit_middleware.install(app)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=ALLOW_ORIGINS,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )


    for r in (auth_router, system_router, admin_router, interview_router,
              teams_router, agents_router, webhook_router, runs_router,
              workspace_router, voice_router, voice_id_router, vision_router, mcp_router, memory_router,
              knowledge_router, audit_router, models_router, channels_router, livekit_router,
              messenger_hook_router, messenger_router, builder_bot_router):
        app.include_router(r)

    if FRONTEND_DIR.is_dir():
        class _Fresh(StaticFiles):
            # Revalidate on every load (cheap, uses the file's ETag), so a changed
            # script or style is picked up without a hard refresh.
            def file_response(self, *args, **kw):
                r = super().file_response(*args, **kw)
                r.headers["Cache-Control"] = "no-cache"
                return r

        app.mount("/static", _Fresh(directory=str(FRONTEND_DIR)),
                  name="static")

        @app.get("/", include_in_schema=False)
        def index() -> FileResponse:
            return FileResponse(str(INDEX))

    return app


app = create_app()
