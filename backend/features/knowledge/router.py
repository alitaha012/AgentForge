"""A team's knowledge: upload files, add text or a web page, and search them."""
from __future__ import annotations

from typing import Any, Dict, List

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel

from ..auth.dependencies import current_user
from ..teams import repository as teams_repo
from ..teams.schema import TeamSpec
from ..workspace import uploads
from . import extract, repository, service

router = APIRouter(tags=["knowledge"])

TOOL = "search_knowledge"


class TextIn(BaseModel):
    title: str = ""
    text: str


class UrlIn(BaseModel):
    url: str


class GrantsIn(BaseModel):
    agents: Dict[str, bool]


def _team(team_id: str, user: dict) -> dict:
    team = teams_repo.get_team(team_id, user["id"])
    if not team:
        raise HTTPException(404, "unknown team")
    return team


def _view(team: dict) -> Dict[str, Any]:
    spec = TeamSpec.model_validate(team["spec"])
    return {
        "docs": repository.list_docs(team["id"]),
        "totals": repository.totals(team["id"]),
        "limits": {"docs": repository.MAX_DOCS, "passages": repository.MAX_CHUNKS,
                   "file_mb": repository.MAX_FILE_BYTES // (1024 * 1024)},
        "types": extract.SUPPORTED,
        "agents": {a.name: TOOL in a.tools for a in spec.sub_agents},
        "fulltext": repository.FTS,
    }


@router.get("/api/teams/{team_id}/knowledge")
def get_knowledge(team_id: str,
                  user: dict = Depends(current_user)) -> Dict[str, Any]:
    return _view(_team(team_id, user))


def _result(doc: Dict[str, Any]) -> Dict[str, Any]:
    return {"ok": True, "id": doc["id"], "title": doc["title"],
            "chunks": doc["chunks"], "replaced": doc.get("replaced", False),
            "warnings": doc.get("warnings", [])}


async def knowledge_upload(team_id: str, files: List[UploadFile] = File(...),
                           user: dict = Depends(current_user)) -> Dict[str, Any]:
    team = _team(team_id, user)
    results = []
    for f in files[:10]:
        name = f.filename or "upload"
        data = await f.read(repository.MAX_FILE_BYTES + 1)
        try:
            results.append(_result(service.ingest_bytes(team["id"], name, data)))
        except service.IngestError as e:
            results.append({"ok": False, "title": name, "error": str(e)})
    return {"results": results, **_view(_team(team_id, user))}


def knowledge_upload_unavailable(team_id: str) -> Dict[str, Any]:
    raise HTTPException(501, uploads.NO_MULTIPART)


router.post("/api/teams/{team_id}/knowledge/upload")(
    knowledge_upload if uploads.MULTIPART else knowledge_upload_unavailable)


@router.post("/api/teams/{team_id}/knowledge/text")
def add_text(team_id: str, body: TextIn,
             user: dict = Depends(current_user)) -> Dict[str, Any]:
    team = _team(team_id, user)
    try:
        doc = service.ingest_text(team["id"], body.title, body.text)
    except service.IngestError as e:
        raise HTTPException(400, str(e))
    return {**_result(doc), **_view(team)}


@router.post("/api/teams/{team_id}/knowledge/url")
def add_url(team_id: str, body: UrlIn,
            user: dict = Depends(current_user)) -> Dict[str, Any]:
    team = _team(team_id, user)
    try:
        doc = service.ingest_url(team["id"], body.url)
    except service.IngestError as e:
        raise HTTPException(400, str(e))
    return {**_result(doc), **_view(team)}


@router.get("/api/teams/{team_id}/knowledge/search")
def try_search(team_id: str, q: str,
               user: dict = Depends(current_user)) -> Dict[str, Any]:
    """The same search an agent runs, so the owner can see what it would find."""
    team = _team(team_id, user)
    hits = repository.search(team["id"], q, 5)
    return {"query": q, "results": [
        {"title": h["title"], "section": h["section"], "score": h["score"],
         "text": service._clip(h["text"], service.MAX_PASSAGE_CHARS)} for h in hits]}


@router.delete("/api/teams/{team_id}/knowledge/{doc_id}")
def delete_doc(team_id: str, doc_id: str,
               user: dict = Depends(current_user)) -> Dict[str, Any]:
    team = _team(team_id, user)
    if not repository.delete_doc(team["id"], doc_id):
        raise HTTPException(404, "No such document.")
    return {"ok": True, **_view(team)}


@router.put("/api/teams/{team_id}/knowledge/grants")
def set_grants(team_id: str, body: GrantsIn,
               user: dict = Depends(current_user)) -> Dict[str, Any]:
    """Choose which agents may search the documents. Only this tool is added
    or removed; an agent's other tools are untouched."""
    team = _team(team_id, user)
    spec = TeamSpec.model_validate(team["spec"])
    by_name = {a.name: a for a in spec.sub_agents}
    for name in body.agents:
        if name not in by_name:
            raise HTTPException(400, f"No agent named {name} on this team.")
    for name, allowed in body.agents.items():
        a = by_name[name]
        keep = [t for t in a.tools if t != TOOL]
        a.tools = keep + ([TOOL] if allowed else [])
    teams_repo.update_team_spec(team_id, spec.model_dump(by_alias=True),
                                note="knowledge search changed")
    return _view(teams_repo.get_team(team_id, user["id"]))
