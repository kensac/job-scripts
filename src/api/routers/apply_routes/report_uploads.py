"""Resumable page reports from the browser extension."""

from __future__ import annotations

import base64
import uuid

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field

from api import db
from api.apply import report_storage
from api.apply.report_storage import REPORT_CHUNK_BYTES
from api.auth import require_user
from api.identity import AuthedUser
from api.problem import SIZE_REFUSALS, refuse
from api.routers.apply_routes.events import record_apply_event
from api.routers.apply_routes.models import ReportCreated

router = APIRouter()


class ReportUploadStart(BaseModel):
    id: uuid.UUID
    url: str = Field(min_length=1, max_length=2000)
    note: str = Field(default="", max_length=4000)
    title: str | None = Field(default=None, max_length=2000)
    field_count: int = Field(ge=0)
    chunk_count: int = Field(ge=1)


class ReportUploadReceipt(BaseModel):
    id: uuid.UUID
    chunk_count: int
    received_chunks: int
    report_id: int | None


class ReportChunk(BaseModel):
    index: int
    data: str


def _receipt(upload_id: uuid.UUID, receipt: report_storage.Receipt) -> ReportUploadReceipt:
    return ReportUploadReceipt(
        id=upload_id,
        chunk_count=receipt.chunk_count,
        received_chunks=receipt.received_chunks,
        report_id=receipt.report_id,
    )


@router.post("/user/apply/report-uploads", status_code=201)
def start_report_upload(
    body: ReportUploadStart, user: AuthedUser = Depends(require_user)
) -> ReportUploadReceipt:
    receipt = report_storage.start_upload(
        user.id,
        body.id,
        url=body.url,
        note=body.note,
        title=body.title,
        field_count=body.field_count,
        chunk_count=body.chunk_count,
    )
    return _receipt(body.id, receipt)


@router.get("/user/apply/report-uploads/{upload_id}")
def get_report_upload(
    upload_id: uuid.UUID, user: AuthedUser = Depends(require_user)
) -> ReportUploadReceipt:
    return _receipt(upload_id, report_storage.receipt(upload_id, user.id))


@router.put("/user/apply/report-uploads/{upload_id}/chunks/{chunk_index}", responses=SIZE_REFUSALS)
async def put_report_chunk(
    upload_id: uuid.UUID,
    chunk_index: int,
    request: Request,
    user: AuthedUser = Depends(require_user),
) -> ReportUploadReceipt:
    data = bytearray()
    async for part in request.stream():
        if len(data) + len(part) > REPORT_CHUNK_BYTES:
            raise refuse(413, "REPORT_CHUNK_TOO_LARGE", "report chunk exceeds 64 KiB")
        data.extend(part)
    if not data:
        raise refuse(400, "EMPTY_CHUNK", "report chunk is empty")
    receipt = report_storage.store_chunk(user.id, upload_id, chunk_index, bytes(data))
    return _receipt(upload_id, receipt)


@router.post("/user/apply/report-uploads/{upload_id}/complete", status_code=201)
def complete_report_upload(
    upload_id: uuid.UUID, user: AuthedUser = Depends(require_user)
) -> ReportCreated:
    completed = report_storage.complete_upload(user.id, upload_id)
    if completed.created:
        record_apply_event(
            "apply_page_reported", user, host=completed.host, has_note=bool(completed.note.strip())
        )
    return ReportCreated(**completed.report)


@router.get("/user/apply/reports/{report_id}/chunks/{chunk_index}")
def get_report_chunk(
    report_id: int,
    chunk_index: int,
    user: AuthedUser = Depends(require_user),
) -> ReportChunk:
    row = db.query_one(
        "SELECT c.body FROM application_reports r "
        "JOIN application_report_uploads u ON u.report_id = r.id "
        "JOIN application_report_chunks c ON c.upload_id = u.id "
        "WHERE r.id = %s AND r.user_id = %s AND c.chunk_index = %s",
        (report_id, user.id, chunk_index),
    )
    if row is None:
        raise refuse(404, "NOT_FOUND", "unknown report chunk")
    return ReportChunk(index=chunk_index, data=base64.b64encode(row["body"]).decode("ascii"))
