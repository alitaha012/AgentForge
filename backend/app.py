"""The application: middleware, routers, and the page itself.

Every endpoint lives in its feature's own router. This module only decides
what is mounted and in which order, so the shape of the API is readable in
one screen.
"""
from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .config import ALLOW_ORIGINS, FRONTEND_DIR
from .features.admin.router import router as admin_router
from .features.auth.router import router as auth_router
from .features.interview.router import router as interview_router
from .features.runs.router import router as runs_router
from .features.system.router import router as system_router
from .features.teams.agents_router import router as agents_router
from .features.teams.router import router as teams_router
from .features.voice.router import router as voice_router
from .features.workspace.router import router as workspace_router
from .security import headers

INDEX = FRONTEND_DIR / "index.html"


def create_app() -> FastAPI:
    app = FastAPI(title="AgentForge", version="0.3")

    @app.middleware("http")
    async def _security_headers(request: Request, call_next):
        """Every response carries the headers; only HTML carries the policy.

        A JSON reply does not need a content policy, and sending one on every
        API call is noise in the logs for no gain.
        """
        response = await call_next(request)
        for k, v in headers.HEADERS.items():
            response.headers.setdefault(k, v)
        if "text/html" in response.headers.get("content-type", ""):
            headers.apply(response, INDEX)
        return response

    # Credentials ride in a cookie, so a wildcard origin is not acceptable
    # here: any page could then drive this API as the signed-in user.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=ALLOW_ORIGINS,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # Order matters only for readability; FastAPI matches on the full path.
    for r in (auth_router, system_router, admin_router, interview_router,
              teams_router, agents_router, runs_router, workspace_router,
              voice_router):
        app.include_router(r)

    if FRONTEND_DIR.is_dir():
        app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)),
                  name="static")

        @app.get("/", include_in_schema=False)
        def index() -> FileResponse:
            return FileResponse(str(INDEX))

    return app


app = create_app()
