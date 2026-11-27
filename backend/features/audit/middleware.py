"""Record every change made through the API, whoever makes it.

Reads are not recorded, and request bodies never are (they can hold
passwords, keys and private text). What is kept: who, which route, which
team, the HTTP result and the caller's address. Routes that write their own,
richer line (sign-in, approvals, sharing) are skipped here to avoid doubles.
"""
from __future__ import annotations

from fastapi import FastAPI, Request

from ...config import COOKIE_NAME
from ..auth import service as auth_service
from . import repository

CHANGING = {"POST", "PUT", "PATCH", "DELETE"}
SKIP_PREFIXES = ("/api/chat", "/api/session", "/api/voice", "/api/live")
EXPLICIT = {
    ("POST", "/api/auth/login"), ("POST", "/api/auth/signup"),
    ("POST", "/api/approvals/{approval_id}/decide"),
    ("PUT", "/api/teams/{team_id}/members/{username}"),
    ("DELETE", "/api/teams/{team_id}/members/{username}"),
}

LABELS = {
    ("POST", "/api/auth/logout"): "auth.logout",
    ("POST", "/api/auth/password"): "auth.password",
    ("POST", "/api/auth/sessions/revoke"): "auth.sessions_revoked",
    ("POST", "/api/spec/{session_id}/confirm"): "team.create",
    ("DELETE", "/api/teams/{team_id}"): "team.delete",
    ("POST", "/api/teams/{team_id}/clone"): "team.clone",
    ("PATCH", "/api/teams/{team_id}/active"): "team.switch",
    ("PATCH", "/api/teams/{team_id}/schedule"): "team.schedule",
    ("PATCH", "/api/teams/{team_id}/approvals"): "team.approval_agents",
    ("PUT", "/api/teams/{team_id}/limits"): "team.limits",
    ("PUT", "/api/teams/{team_id}/workflow"): "team.workflow",
    ("PUT", "/api/teams/{team_id}/learning"): "team.learning",
    ("PATCH", "/api/teams/{team_id}/lessons/{run_id}"): "team.lesson",
    ("POST", "/api/teams/{team_id}/run"): "run.start",
    ("POST", "/api/runs/{run_id}/cancel"): "run.cancel",
    ("POST", "/api/runs/{run_id}/replay"): "run.replay",
    ("POST", "/api/runs/{run_id}/resume"): "run.resume",
    ("PATCH", "/api/teams/{team_id}/agents/{agent_name}"): "agent.edit",
    ("DELETE", "/api/teams/{team_id}/agents/{agent_name}"): "agent.delete",
    ("POST", "/api/teams/{team_id}/agents/{agent_name}/clone"): "agent.clone",
    ("PUT", "/api/teams/{team_id}/agents/{agent_name}/memory"): "agent.memory",
    ("POST", "/api/teams/{team_id}/knowledge/text"): "knowledge.add",
    ("POST", "/api/teams/{team_id}/knowledge/url"): "knowledge.add",
    ("DELETE", "/api/teams/{team_id}/knowledge/{doc_id}"): "knowledge.delete",
    ("PUT", "/api/teams/{team_id}/knowledge/grants"): "knowledge.grants",
    ("POST", "/api/teams/{team_id}/memory"): "memory.add",
    ("PATCH", "/api/teams/{team_id}/memory/{note_id}"): "memory.edit",
    ("DELETE", "/api/teams/{team_id}/memory/{note_id}"): "memory.delete",
    ("DELETE", "/api/teams/{team_id}/memory"): "memory.clear",
    ("PUT", "/api/teams/{team_id}/memory/settings"): "memory.settings",
    ("POST", "/api/teams/{team_id}/workspace/adopt"): "workspace.adopt",
    ("DELETE", "/api/teams/{team_id}/workspace/{name:path}"): "workspace.delete",
    ("POST", "/api/mcp/servers"): "connector.add",
    ("POST", "/api/teams/{team_id}/webhook/trigger"): "webhook.trigger",
    ("POST", "/api/teams/{team_id}/webhook/rotate"): "webhook.rotate",
    ("DELETE", "/api/mcp/servers/{sid}"): "connector.delete",
    ("PUT", "/api/mcp/servers/{sid}/tools"): "connector.tools",
    ("POST", "/api/admin/users/{target}/toolsets"): "admin.toolsets",
    ("PATCH", "/api/teams/{team_id}/webhook"): "webhook.settings",
    ("POST", "/api/teams/{team_id}/webhook/disable"): "webhook.disable",
}


def install(app: FastAPI) -> None:
    @app.middleware("http")
    async def _audit(request: Request, call_next):
        response = await call_next(request)
        try:
            method, path = request.method, request.url.path
            if method not in CHANGING or not path.startswith("/api/"):
                return response
            if path.startswith(SKIP_PREFIXES):
                return response
            route = request.scope.get("route")
            template = getattr(route, "path", path)
            if (method, template) in EXPLICIT:
                return response
            params = request.path_params or {}
            user = auth_service.user_for_token(
                request.cookies.get(COOKIE_NAME, "")) or {}
            action = LABELS.get((method, template)) or \
                f"{method.lower()} {template}"
            target = next((str(v) for k, v in params.items()
                           if k not in ("team_id", "run_id")), "")
            ip = request.client.host if request.client else ""
            repository.record(
                user, action, team_id=str(params.get("team_id", "")),
                target=target or str(params.get("run_id", "")),
                status=response.status_code, ip=ip)
        except Exception:
            pass
        return response
