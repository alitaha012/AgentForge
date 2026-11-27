"""Connectors: tool servers a user has connected, and which of their tools
agents may use."""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from ..auth.dependencies import current_user
from ..teams import repository as teams_repo
from ..teams.schema import TeamSpec
from . import repository as repo
from . import dify as dify_app
from . import dify_kb
from . import service
from .client import McpError, check_url

router = APIRouter(prefix="/api/mcp", tags=["connectors"])

_HEADER_RE = re.compile(r"^[A-Za-z0-9-]{1,40}$")
# Headers a connection depends on or that could confuse a proxy; the user
# can't override them with a credential field.
_FORBIDDEN = {"host", "content-length", "content-type", "connection",
              "transfer-encoding", "accept", "mcp-session-id",
              "mcp-protocol-version", "upgrade", "te", "trailer"}


class ServerIn(BaseModel):
    name: Optional[str] = Field(None, max_length=40)
    url: str = Field(..., max_length=2000)
    header_name: str = Field("", max_length=40)
    # None keeps the stored credential; "" removes it.
    header_value: Optional[str] = Field(None, max_length=2000)
    # "mcp" for a tool server, "dify" for a Dify app (url = its API address,
    # header_value = the app key).
    kind: str = Field("mcp", pattern="^(mcp|dify|dify_kb)$")
    # For a Dify knowledge base: its id (url = the API address).
    dataset_id: str = Field("", max_length=64)


def _dify_key(body: "ServerIn") -> "ServerIn":
    """For a Dify app the key travels as Authorization: Bearer <key>; accept
    the bare key as Dify shows it."""
    if body.kind in ("dify", "dify_kb"):
        body.header_name = "Authorization"
        v = (body.header_value or "").strip()
        if v and not v.lower().startswith("bearer "):
            body.header_value = "Bearer " + v
    return body


class ToolsIn(BaseModel):
    enabled: List[str] = Field(default_factory=list, max_length=200)


def _check(url: str, header_name: str, header_value: Optional[str]) -> None:
    reason = check_url(url)
    if reason:
        raise HTTPException(400, reason)
    if header_name:
        if not _HEADER_RE.match(header_name) or header_name.lower() in _FORBIDDEN:
            raise HTTPException(400, "That header name can't be used.")
    if header_value and ("\n" in header_value or "\r" in header_value):
        raise HTTPException(400, "The credential can't contain line breaks.")
    if header_value and not header_name:
        raise HTTPException(400, "Say which header carries the credential "
                                 "(usually Authorization).")


def _kb_address(body: "ServerIn") -> "ServerIn":
    """A knowledge base is stored as <api address>/datasets/<id>."""
    if body.kind != "dify_kb":
        return body
    if body.dataset_id:
        try:
            body.url = dify_kb.compose_url(body.url, body.dataset_id)
        except ValueError as e:
            raise HTTPException(400, str(e))
    elif not dify_kb.has_dataset(body.url):
        raise HTTPException(400, "Give the knowledge base id.")
    return body


def _own(sid: str, user: dict) -> Dict[str, Any]:
    s = repo.get_server(user["id"], sid)
    if not s:
        raise HTTPException(404, "No such connector.")
    return s


@router.post("/dify/check")
def check_dify(body: ServerIn, user: dict = Depends(current_user)) -> Dict[str, Any]:
    """Try a Dify address and app key without saving anything: is it
    reachable, what kind of app is it, and what can an agent send it."""
    body.kind = "dify"
    body = _dify_key(body)
    if not body.header_value:
        raise HTTPException(400, "Paste the Dify app key.")
    _check(body.url, body.header_name, body.header_value)
    server = {"url": body.url.strip(), "header_name": body.header_name,
              "header_value": body.header_value}
    try:
        return dify_app.check(server)
    except McpError as e:
        return {"ok": False, "problem": str(e), "name": "", "description": "",
                "mode": "", "streams": False, "inputs": [], "skipped_inputs": []}


@router.get("/servers")
def list_servers(user: dict = Depends(current_user)) -> Dict[str, Any]:
    return {"servers": [repo.view(s) for s in repo.list_servers(user["id"])]}


@router.post("/servers", status_code=201)
def add_server(body: ServerIn, user: dict = Depends(current_user)) -> Dict[str, Any]:
    body = _dify_key(body)
    if body.kind == "dify" and not body.header_value:
        raise HTTPException(400, "Paste the Dify app key.")
    if body.kind == "dify_kb" and not body.header_value:
        raise HTTPException(400, "Paste the Dify knowledge-base key.")
    body = _kb_address(body)
    name = repo.slug(body.name or "")
    if not repo.NAME_RE.match(name):
        raise HTTPException(400, "Give it a short name using letters, numbers "
                                 "and underscores, starting with a letter.")
    _check(body.url, body.header_name, body.header_value)
    if len(repo.list_servers(user["id"])) >= repo.MAX_SERVERS:
        raise HTTPException(400, f"You can connect up to {repo.MAX_SERVERS} servers.")
    if repo.find_by_name(user["id"], name):
        raise HTTPException(400, "You already have a connector with that name.")
    sid = repo.create(user["id"], name, body.url.strip(), body.header_name,
                      body.header_value or "", body.kind)
    service.refresh(repo.get_server(user["id"], sid))
    return repo.view(repo.get_server(user["id"], sid))


@router.patch("/servers/{sid}")
def edit_server(sid: str, body: ServerIn,
                user: dict = Depends(current_user)) -> Dict[str, Any]:
    cur = _own(sid, user)
    body.kind = cur["kind"]
    body = _kb_address(_dify_key(body))
    _check(body.url, body.header_name, body.header_value)
    repo.update(sid, body.url.strip(), body.header_name, body.header_value)
    service.refresh(repo.get_server(user["id"], sid))
    return repo.view(repo.get_server(user["id"], sid))


@router.post("/servers/{sid}/refresh")
def refresh_server(sid: str, user: dict = Depends(current_user)) -> Dict[str, Any]:
    service.refresh(_own(sid, user))
    return repo.view(repo.get_server(user["id"], sid))


@router.put("/servers/{sid}/tools")
def set_tools(sid: str, body: ToolsIn,
              user: dict = Depends(current_user)) -> Dict[str, Any]:
    s = _own(sid, user)
    known = {t["key"] for t in s["tools"]}
    unknown = [k for k in body.enabled if k not in known]
    if unknown:
        raise HTTPException(400, "Unknown tool: " + unknown[0])
    repo.set_enabled(sid, body.enabled)
    return repo.view(repo.get_server(user["id"], sid))


@router.delete("/servers/{sid}")
def delete_server(sid: str, user: dict = Depends(current_user)) -> Dict[str, Any]:
    if not repo.delete(user["id"], sid):
        raise HTTPException(404, "No such connector.")
    return {"ok": True}


# ---- which of a team's agents may use which connector tools ------------------

class GrantsIn(BaseModel):
    # agent name -> connector tool names (mcp__server__tool)
    agents: Dict[str, List[str]] = Field(default_factory=dict)


def _team(team_id: str, user: dict) -> Dict[str, Any]:
    team = teams_repo.get_team(team_id, user["id"])
    if not team:
        raise HTTPException(404, "No such team.")
    return team


def _grants_view(spec: TeamSpec, user: dict) -> Dict[str, Any]:
    available = [t["full_name"] for s in repo.list_servers(user["id"])
                 for t in repo.view(s)["tools"] if t["enabled"]]
    return {"available": available,
            "agents": {a.name: [t for t in a.tools if service.is_connector_tool(t)]
                       for a in spec.sub_agents}}


@router.get("/teams/{team_id}/grants")
def get_grants(team_id: str, user: dict = Depends(current_user)) -> Dict[str, Any]:
    team = _team(team_id, user)
    return _grants_view(TeamSpec.model_validate(team["spec"]), user)


@router.put("/teams/{team_id}/grants")
def set_grants(team_id: str, body: GrantsIn,
               user: dict = Depends(current_user)) -> Dict[str, Any]:
    """Choose which connector tools each agent may call. Only tools the owner
    has switched on can be granted; an agent's other tools are untouched."""
    team = _team(team_id, user)
    spec = TeamSpec.model_validate(team["spec"])
    by_name = {a.name: a for a in spec.sub_agents}
    for agent, tools in body.agents.items():
        if agent not in by_name:
            raise HTTPException(400, f"No agent named {agent} on this team.")
        bad = service.problems(user["id"], tools)
        if bad or any(not service.is_connector_tool(t) for t in tools):
            raise HTTPException(400, (bad or ["Only connector tools can be "
                                              "granted here."])[0])
    for agent, tools in body.agents.items():
        a = by_name[agent]
        keep = [t for t in a.tools if not service.is_connector_tool(t)]
        a.tools = keep + sorted(set(tools))
    teams_repo.update_team_spec(team_id, spec.model_dump(by_alias=True),
                                note="connector tools changed")
    return _grants_view(spec, user)
