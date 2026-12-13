"""Read a stored PDF into resume text once its upload is complete.

The reading is here; every change to the upload and the resume it becomes is
api.resumes.uploads.
"""

from __future__ import annotations

import tempfile
import uuid
from typing import Any

lazy from pypdf import PdfReader

from api import db
from api.config_keys.applications import RESUME_PDF_UPLOADS_ENABLED
from api.resumes import uploads
from api.resumes.text_versions import store_text
from core.payloads.blob_parts import BlobPart, BlobPartStore


def _parts(upload_id: uuid.UUID, first: int, count: int) -> list[dict[str, Any]]:
    return db.query(
        "SELECT part_index, sha256, size FROM resume_upload_parts "
        "WHERE upload_id = %s AND part_index >= %s "
        "ORDER BY part_index LIMIT %s",
        (upload_id, first, count),
    )


def _extract(upload_id: uuid.UUID, user_id: int, size: int, part_count: int) -> uuid.UUID:
    store = BlobPartStore.from_env()
    with tempfile.TemporaryFile() as pdf:
        next_part = 0
        written = 0
        while next_part < part_count:
            # Metadata stays bounded even when the file has many parts.
            rows = _parts(upload_id, next_part, 100)
            if not rows:
                raise RuntimeError("a stored PDF part is missing")
            for row in rows:
                if row["part_index"] != next_part:
                    raise RuntimeError("a stored PDF part is missing")
                part = BlobPart(upload_id, next_part, row["sha256"], row["size"])
                store.copy_to(part, pdf)
                written += part.size
                next_part += 1
        if written != size:
            raise RuntimeError("stored PDF size differs from its receipt")
        pdf.seek(0)
        reader = PdfReader(pdf)

        def page_text():
            for index, page in enumerate(reader.pages):
                if index:
                    yield "\n"
                yield page.extract_text() or ""

        version_id, _ = store_text(user_id, page_text())
    return version_id


async def handle_process_resume_upload(payload: dict[str, Any]) -> None:
    upload_id = uuid.UUID(payload["upload_id"])
    upload = uploads.begin_processing(upload_id)
    if upload is None:
        return
    try:
        if not RESUME_PDF_UPLOADS_ENABLED.read():
            raise RuntimeError("PDF uploads are paused")
        version_id = _extract(upload_id, upload["user_id"], upload["size"], upload["next_part"])
        uploads.finish(upload_id, upload, version_id)
    except Exception as exc:
        uploads.fail(upload_id, str(exc))
        raise
