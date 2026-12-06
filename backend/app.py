"""Builds the FastAPI app: routers, security headers, static files and the startup work."""
from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, Response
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
from .features.voice import service as voice_service
from .features.voice import tts as voice_tts
from .features.voice.router import router as voice_router
from .features.voice.id_router import router as voice_id_router
from .features.vision.router import router as vision_router
from .features.workspace.router import router as workspace_router
from .security import headers
from .security import versioned

INDEX = FRONTEND_DIR / "index.html"

def _logging() -> None:
    """Show our own log lines (model call timings, slow calls) in the console."""
    import logging
    import os
    log = logging.getLogger("agentforge")
    if not log.handlers:
        h = logging.StreamHandler()
        h.setFormatter(logging.Formatter("%(levelname)s:  [%(name)s] %(message)s"))
        log.addHandler(h)
        log.propagate = False
    log.setLevel(os.getenv("AGENTFORGE_LOG", "INFO").upper())

    class _QuietStatic(logging.Filter):
        """Hide '304 Not Modified' for static files: the browser reusing its
        cached copy is normal, and dozens of them bury the real lines."""
        def filter(self, record: logging.LogRecord) -> bool:
            msg = record.getMessage()
            return not ("/static/" in msg and msg.rstrip().endswith(" 304"))

    access = logging.getLogger("uvicorn.access")
    if not any(isinstance(f, _QuietStatic) for f in access.filters):
        access.addFilter(_QuietStatic())


def create_app() -> FastAPI:
    _logging()
    app = FastAPI(title="AgentForge", version="0.3")

    @app.get("/favicon.ico", include_in_schema=False)
    def _favicon() -> Response:
        # No icon file ships; answer "nothing here" instead of a 404 line.
        return Response(status_code=204)

    @app.on_event("startup")
    def _warm_voice() -> None:
        voice_service.warm_in_background()
        voice_tts.warm_in_background()

    @app.on_event("startup")
    def _warm_models() -> None:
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
        runs_repository.reconcile_stuck_runs()

    @app.on_event("startup")
    def _start_scheduler() -> None:
        runs_scheduler.start()
        telegram_channel.start()
        builder_bot_channel.start()

    @app.middleware("http")
    async def _security_headers(request: Request, call_next):
        response = await call_next(request)
        for k, v in headers.HEADERS.items():
            response.headers.setdefault(k, v)
        if "text/html" in response.headers.get("content-type", ""):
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
            def file_response(self, *args, **kw):
                r = super().file_response(*args, **kw)
                r.headers["Cache-Control"] = "no-cache"
                return r

        app.mount("/static", _Fresh(directory=str(FRONTEND_DIR)),
                  name="static")

        @app.get("/", include_in_schema=False)
        def index() -> HTMLResponse:
            return HTMLResponse(versioned.render(INDEX, FRONTEND_DIR),
                                headers={"Cache-Control": "no-cache"})

    return app

app = create_app()
