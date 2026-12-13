"""Read and edit complete resume text in bounded parts."""

from __future__ import annotations

import datetime
import uuid

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field

from api import db
from api.auth import require_user
from api.identity import AuthedUser
from api.problem import refuse
from api.resumes import revisions, text_versions

router = APIRouter()
TEXT_PART_BYTES = 131_072


class TextVersionStart(BaseModel):
    id: uuid.UUID


class TextVersionComplete(BaseModel):
    part_count: int = Field(gt=0)
    chars: int = Field(gt=0)
    base_updated_at: datetime.datetime


class NewTextComplete(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    part_count: int = Field(gt=0)
    chars: int = Field(gt=0)


class CompletedResume(BaseModel):
    resume_id: int


class TextVersionInfo(BaseModel):
    version_id: uuid.UUID | None
    chars: int
    part_count: int
    updated_at: datetime.datetime


class TextPart(BaseModel):
    text: str


def _resume(resume_id: int, user_id: int) -> dict:
    row = db.query_one(
        "SELECT id, text_version_id, updated_at FROM user_resumes WHERE id = %s AND user_id = %s",
        (resume_id, user_id),
    )
    if row is None:
        raise refuse(404, "NOT_FOUND", "unknown resume")
    return row


@router.get("/user/resumes/{resume_id}/text")
def text_info(resume_id: int, user: AuthedUser = Depends(require_user)) -> TextVersionInfo:
    row = _resume(resume_id, user.id)
    if row["text_version_id"] is None:
        raise refuse(503, "TEXT_UNAVAILABLE", "the saved resume text is unavailable")
    version = db.query_one(
        "SELECT chars, part_count FROM resume_text_versions WHERE id = %s AND ready",
        (row["text_version_id"],),
    )
    if version is None:
        raise refuse(503, "TEXT_UNAVAILABLE", "the saved resume text is unavailable")
    return TextVersionInfo(
        version_id=row["text_version_id"],
        chars=version["chars"],
        part_count=version["part_count"],
        updated_at=row["updated_at"],
    )


@router.get("/user/resumes/{resume_id}/text/parts/{index}")
def text_part(resume_id: int, index: int, user: AuthedUser = Depends(require_user)) -> TextPart:
    if index < 0:
        raise refuse(404, "NOT_FOUND", "unknown text part")
    row = _resume(resume_id, user.id)
    if row["text_version_id"] is None:
        raise refuse(503, "TEXT_UNAVAILABLE", "the saved resume text is unavailable")
    part = db.query_one(
        "SELECT p.text FROM resume_text_parts p JOIN resume_text_versions v "
        "ON v.id = p.version_id WHERE p.version_id = %s AND p.part_index = %s AND v.ready",
        (row["text_version_id"], index),
    )
    if part is None:
        raise refuse(404, "NOT_FOUND", "unknown text part")
    return TextPart(**part)


@router.get("/user/resume-text-versions/{version_id}/parts/{index}")
def pinned_text_part(
    version_id: uuid.UUID, index: int, user: AuthedUser = Depends(require_user)
) -> TextPart:
    if index < 0:
        raise refuse(404, "NOT_FOUND", "unknown text part")
    part = db.query_one(
        "SELECT p.text FROM resume_text_parts p JOIN resume_text_versions v "
        "ON v.id = p.version_id WHERE p.version_id = %s AND p.part_index = %s "
        "AND v.user_id = %s AND v.ready",
        (version_id, index, user.id),
    )
    if part is None:
        raise refuse(404, "NOT_FOUND", "unknown text part")
    return TextPart(**part)


@router.post("/user/resumes/{resume_id}/text-versions", status_code=201)
def start_text_version(
    resume_id: int, user: AuthedUser = Depends(require_user)
) -> TextVersionStart:
    _resume(resume_id, user.id)
    return start_new_text_version(user)


@router.post("/user/resume-text-versions", status_code=201)
def start_new_text_version(user: AuthedUser = Depends(require_user)) -> TextVersionStart:
    return TextVersionStart(id=text_versions.start_version(user.id))


@router.put("/user/resumes/{resume_id}/text-versions/{version_id}/parts/{index}")
async def put_text_part(
    resume_id: int,
    version_id: uuid.UUID,
    index: int,
    request: Request,
    user: AuthedUser = Depends(require_user),
) -> TextPart:
    _resume(resume_id, user.id)
    return await _write_part(version_id, index, request, user)


@router.put("/user/resume-text-versions/{version_id}/parts/{index}")
async def put_new_text_part(
    version_id: uuid.UUID,
    index: int,
    request: Request,
    user: AuthedUser = Depends(require_user),
) -> TextPart:
    return await _write_part(version_id, index, request, user)


async def _write_part(
    version_id: uuid.UUID, index: int, request: Request, user: AuthedUser
) -> TextPart:
    """Read one UTF-8 text part of a version and store it
    (`api.resumes.text_versions.store_part`)."""
    if index < 0:
        raise refuse(400, "PART_ORDER", "part number must be nonnegative")
    data = bytearray()
    async for chunk in request.stream():
        if len(chunk) > TEXT_PART_BYTES - len(data):
            raise refuse(413, "PART_TOO_LARGE", "send text in smaller parts")
        data.extend(chunk)
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise refuse(400, "INVALID_TEXT", "text must be UTF-8") from exc
    if not text:
        raise refuse(400, "EMPTY_PART", "a text part needs characters")
    text_versions.store_part(version_id, user.id, index, text)
    return TextPart(text=text)


@router.post("/user/resume-text-versions/{version_id}/complete")
def complete_new_text_version(
    version_id: uuid.UUID,
    body: NewTextComplete,
    user: AuthedUser = Depends(require_user),
) -> CompletedResume:
    resume_id = revisions.save_sent_text(
        user.id, body.name.strip(), version_id, body.part_count, body.chars
    )
    return CompletedResume(resume_id=resume_id)


@router.post("/user/resumes/{resume_id}/text-versions/{version_id}/complete")
def complete_text_version(
    resume_id: int,
    version_id: uuid.UUID,
    body: TextVersionComplete,
    user: AuthedUser = Depends(require_user),
) -> TextVersionInfo:
    saved = revisions.replace_text(
        resume_id, user.id, version_id, body.part_count, body.chars, body.base_updated_at
    )
    return TextVersionInfo(
        version_id=version_id,
        chars=saved.chars,
        part_count=saved.part_count,
        updated_at=saved.updated_at,
    )
