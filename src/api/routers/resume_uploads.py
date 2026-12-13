"""Resumable PDF transfer backed by verified object parts."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

from api.auth import require_user
from api.config_keys.applications import RESUME_PDF_UPLOADS_ENABLED
from api.identity import AuthedUser
from api.problem import refuse
from api.resumes import uploads
from core.payloads.blob_parts import PART_BYTES

router = APIRouter()


class ResumeUploadStart(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    filename: str = Field(min_length=1, max_length=200)
    size: int = Field(gt=0)


class ResumeUploadState(BaseModel):
    id: uuid.UUID
    status: str
    size: int
    received_size: int
    next_part: int
    completed_resume_id: int | None
    error: str | None


@router.post("/user/resume-uploads", status_code=201)
def start_upload(
    body: ResumeUploadStart, user: AuthedUser = Depends(require_user)
) -> ResumeUploadState:
    if not RESUME_PDF_UPLOADS_ENABLED.read():
        raise refuse(503, "PDF_UPLOADS_PAUSED", "PDF uploads are paused")
    return ResumeUploadState(**uploads.start(user.id, body.name.strip(), body.filename, body.size))


@router.get("/user/resume-uploads/{upload_id}")
def upload_state(
    upload_id: uuid.UUID, user: AuthedUser = Depends(require_user)
) -> ResumeUploadState:
    row = uploads.find(upload_id, user.id)
    if row is None:
        raise refuse(404, "NOT_FOUND", "unknown upload")
    return ResumeUploadState(**row)


@router.put("/user/resume-uploads/{upload_id}/parts/{index}")
async def put_part(
    upload_id: uuid.UUID,
    index: int,
    request: Request,
    user: AuthedUser = Depends(require_user),
) -> ResumeUploadState:
    if index < 0:
        raise refuse(400, "PART_ORDER", "part number must be nonnegative")
    data = bytearray()
    async for chunk in request.stream():
        if len(chunk) > PART_BYTES - len(data):
            raise refuse(413, "PART_TOO_LARGE", "send this file in smaller parts")
        data.extend(chunk)
    if not data:
        raise refuse(400, "EMPTY_PART", "a part needs bytes")
    row = await run_in_threadpool(uploads.store_part, upload_id, user.id, index, bytes(data))
    return ResumeUploadState(**row)


@router.post("/user/resume-uploads/{upload_id}/complete")
def complete_upload(
    upload_id: uuid.UUID, user: AuthedUser = Depends(require_user)
) -> ResumeUploadState:
    if not RESUME_PDF_UPLOADS_ENABLED.read():
        raise refuse(503, "PDF_UPLOADS_PAUSED", "PDF uploads are paused")
    return ResumeUploadState(**uploads.complete(upload_id, user.id))
