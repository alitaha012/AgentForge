"""The only way files reach a team.

Agents cannot open the user's disk; anything they need is copied into the
team's own folder first. Every route here is scoped to the caller, so one
account's workspace is invisible to another.
"""
from __future__ import annotations

from typing import Any, Dict, List

from fastapi.responses import FileResponse
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile

from ..auth.dependencies import current_user
from ..interview import repository as interview_repo
from ..teams import repository as teams_repo
from ..teams import builder
from . import jail
from . import provenance
from . import uploads

router = APIRouter(tags=["workspace"])


def _team_or_404(team_id: str, user: dict) -> dict:
    team = teams_repo.get_team(team_id, user["id"])
    if not team:
        # Same answer whether the team is missing or belongs to someone else:
        # a different message would confirm that another user's team exists.
        raise HTTPException(404, "unknown team")
    return team


# ---------------------------------------------------------------- a team's files
@router.get("/api/teams/{team_id}/workspace")
def workspace_list(team_id: str,
                   user: dict = Depends(current_user)) -> Dict[str, Any]:
    """What this team can see."""
    team = _team_or_404(team_id, user)
    root = jail.ensure(user["username"], team["name"])
    return {"files": uploads.describe(root), "note": jail.advice(),
            "usage": jail.usage(root)}


async def workspace_upload(team_id: str,
                           files: List[UploadFile] = File(...),
                           paths: List[str] = Form(default=[]),
                           user: dict = Depends(current_user)) -> Dict[str, Any]:
    """Put files where the team can reach them, folders included."""
    team = _team_or_404(team_id, user)
    root = jail.ensure(user["username"], team["name"])
    saved = await uploads.receive_all(files, paths, root)
    # Note what a person put here. Everything else in the workspace is then
    # known to be output, including files that predate this record.
    provenance.record_supplied(builder.team_dir(team["name"],
                                                user["username"]), saved)
    return {"ok": True, "saved": saved, "files": uploads.describe(root)}


def workspace_upload_unavailable(team_id: str) -> Dict[str, Any]:
    raise HTTPException(501, uploads.NO_MULTIPART)


# Registration, not definition, is what inspects the signature and raises, so
# the route carrying UploadFile is only ever handed to FastAPI when the parser
# behind it exists.
router.post("/api/teams/{team_id}/workspace")(
    workspace_upload if uploads.MULTIPART else workspace_upload_unavailable)


@router.get("/api/teams/{team_id}/workspace/file/{name:path}")
def workspace_download(team_id: str, name: str,
                       user: dict = Depends(current_user)) -> FileResponse:
    """Hand a workspace file back to the browser.

    The only way out. Agents write into the workspace and the person had no
    way to collect the result except opening the folder on disk, which
    defeats the point of a team you talk to. Scoped exactly like everything
    else here: another account's workspace is a 404, and the path goes
    through the same jail.resolve the agents are held to, so "../" and an
    absolute path are refused rather than sanitised.
    """
    team = _team_or_404(team_id, user)
    root = jail.ensure(user["username"], team["name"])
    try:
        target = jail.resolve(root, name)
    except Exception:
        raise HTTPException(404, "No such file in this workspace.")
    if not target.is_file():
        raise HTTPException(404, "No such file in this workspace.")
    # as an attachment, never inline: a workspace holds files an agent wrote
    # from material we did not author, and an HTML file rendered in this
    # origin would run with the session cookie.
    return FileResponse(target, filename=target.name,
                        media_type="application/octet-stream",
                        content_disposition_type="attachment")


@router.delete("/api/teams/{team_id}/workspace/{name:path}")
def workspace_delete(team_id: str, name: str,
                     user: dict = Depends(current_user)) -> Dict[str, Any]:
    team = _team_or_404(team_id, user)
    root = jail.ensure(user["username"], team["name"])
    try:
        target = jail.resolve(root, name)
    except ValueError:
        raise HTTPException(400, "bad filename")
    if target.is_file():
        target.unlink()
    return {"ok": True}


# ---------------------------------------------------------------- staging
async def session_upload(session_id: str,
                         files: List[UploadFile] = File(...),
                         paths: List[str] = Form(default=[]),
                         user: dict = Depends(current_user)) -> Dict[str, Any]:
    """Accept files during the interview, before any team exists.

    They wait in a per-session folder and are moved into the team's workspace
    the moment it is built, so a person can describe the work and hand over
    the data in one go instead of being told to come back afterwards.
    """
    if interview_repo.session_owner(session_id) != user["id"]:
        raise HTTPException(404, "unknown session")
    root = jail.staging_dir(user["username"], session_id)
    saved = await uploads.receive_all(files, paths, root)
    return {"ok": True, "saved": saved, "files": uploads.describe(root)}


def session_upload_unavailable(session_id: str) -> Dict[str, Any]:
    raise HTTPException(501, uploads.NO_MULTIPART)


router.post("/api/session/{session_id}/files")(
    session_upload if uploads.MULTIPART else session_upload_unavailable)


@router.get("/api/session/{session_id}/files")
def session_files(session_id: str,
                  user: dict = Depends(current_user)) -> Dict[str, Any]:
    if interview_repo.session_owner(session_id) != user["id"]:
        raise HTTPException(404, "unknown session")
    return {"files": uploads.describe(
        jail.staging_dir(user["username"], session_id))}


@router.post("/api/teams/{team_id}/workspace/adopt")
def workspace_adopt(team_id: str, session_id: str = "",
                    user: dict = Depends(current_user)) -> Dict[str, Any]:
    """Move files left in an interview's staging area into an existing team.

    Files dropped while describing the work are held per session and handed
    to the team that session creates. If no team is ever created from it, the
    upload is stranded: it is on disk, it belongs to nobody, and nothing in
    the interface mentions it again. This lets the person put it where they
    meant it to go instead of uploading it a second time.
    """
    team = _team_or_404(team_id, user)
    owner = user["username"]
    if session_id and interview_repo.session_owner(session_id) != user["id"]:
        raise HTTPException(404, "unknown session")

    moved: list = []
    roots = ([session_id] if session_id
             else [d.name for d in jail.all_staging(owner)])
    for sid in roots:
        moved += jail.adopt_staged(owner, sid, team["name"])
    # Adopted interview uploads are the person's files too.
    provenance.record_supplied(builder.team_dir(team["name"], owner), moved)
    return {"moved": moved,
            "files": uploads.describe(jail.ensure(owner, team["name"]))}


@router.get("/api/staging")
def staging_summary(user: dict = Depends(current_user)) -> Dict[str, Any]:
    """Anything uploaded during an interview that never reached a team."""
    owner = user["username"]
    out = []
    for d in jail.all_staging(owner):
        files = uploads.describe(d)
        if files:
            out.append({"session_id": d.name, "files": files})
    return {"stranded": out, "count": sum(len(s["files"]) for s in out)}
