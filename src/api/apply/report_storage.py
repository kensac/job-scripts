"""Every write to the page reports the extension sends: `application_reports`,
and the resumable uploads (`application_report_uploads`,
`application_report_chunks`) that carry a captured page in chunks of at
most `REPORT_CHUNK_BYTES`. The chunks are the only copy of the page.

An upload is started with its declared size, receives each chunk once (a
chunk sent again must be the same bytes), and completes into a report once
every chunk is stored. Each step is safe to repeat, so the extension resumes
an interrupted upload by asking for its receipt.
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

from api import db
from api.problem import refuse

REPORT_CHUNK_BYTES = 64 * 1024

_INSERT_REPORT = (
    "INSERT INTO application_reports (user_id, url, host, note) "
    "VALUES (%s, %s, %s, %s) RETURNING id, created_at"
)


@dataclass(frozen=True)
class Receipt:
    """How far an upload has got: chunks declared and stored, and its
    report once completed."""

    chunk_count: int
    received_chunks: int
    report_id: int | None


@dataclass(frozen=True)
class Completed:
    """A completed upload's report (its id and created_at). `created` is
    False when the upload had already completed and this is its report."""

    report: dict[str, Any]
    host: str
    note: str
    created: bool


def store_page(user_id: int, url: str, note: str, page: dict[str, Any]) -> dict[str, Any]:
    """Store a page sent in one request (older extensions) as a completed
    upload in the chunk format. Returns the report's id and created_at."""
    data = json.dumps(page, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    chunks = [data[i : i + REPORT_CHUNK_BYTES] for i in range(0, len(data), REPORT_CHUNK_BYTES)]
    upload_id = uuid.uuid4()
    host = urlsplit(url).netloc
    with db.transaction():
        report = db.query_one(_INSERT_REPORT, (user_id, url, host, note))
        assert report is not None
        title = page.get("title")
        fields = page.get("fields")
        db.execute(
            "INSERT INTO application_report_uploads "
            "(id, user_id, url, host, note, title, field_count, chunk_count, report_id) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
            (
                upload_id,
                user_id,
                url,
                host,
                note,
                str(title)[:2000] if title is not None else None,
                len(fields) if isinstance(fields, list) else 0,
                len(chunks),
                report["id"],
            ),
        )
        db.executemany(
            "INSERT INTO application_report_chunks (upload_id, chunk_index, body) VALUES (%s, %s, %s)",
            [(upload_id, index, chunk) for index, chunk in enumerate(chunks)],
        )
    return report


def _owned_upload(upload_id: uuid.UUID, user_id: int, *, lock: bool = False) -> dict[str, Any]:
    row = db.query_one(
        "SELECT id, url, host, note, title, field_count, chunk_count, report_id "
        "FROM application_report_uploads "
        "WHERE id = %s AND user_id = %s" + (" FOR UPDATE" if lock else ""),
        (upload_id, user_id),
    )
    if row is None:
        raise refuse(404, "NOT_FOUND", "unknown report upload")
    return row


def _received_chunks(upload_id: uuid.UUID) -> int:
    count = db.query_one(
        "SELECT count(*) AS count FROM application_report_chunks WHERE upload_id = %s",
        (upload_id,),
    )
    return count["count"] if count else 0


def receipt(upload_id: uuid.UUID, user_id: int) -> Receipt:
    """The person's upload as it stands; a 404 when it is not theirs."""
    row = _owned_upload(upload_id, user_id)
    return Receipt(
        chunk_count=row["chunk_count"],
        received_chunks=_received_chunks(upload_id),
        report_id=row["report_id"],
    )


def start_upload(
    user_id: int,
    upload_id: uuid.UUID,
    *,
    url: str,
    note: str,
    title: str | None,
    field_count: int,
    chunk_count: int,
) -> Receipt:
    """Start an upload, or resume the one already started under this id. A
    409 when that one was started with other details."""
    with db.transaction():
        db.execute(
            "INSERT INTO application_report_uploads "
            "(id, user_id, url, host, note, title, field_count, chunk_count) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s) ON CONFLICT (id) DO NOTHING",
            (upload_id, user_id, url, urlsplit(url).netloc, note, title, field_count, chunk_count),
        )
        stored = _owned_upload(upload_id, user_id)
        if (
            stored["url"],
            stored["note"],
            stored["title"],
            stored["field_count"],
            stored["chunk_count"],
        ) != (url, note, title, field_count, chunk_count):
            raise refuse(409, "UPLOAD_CONFLICT", "report upload details changed")
        return receipt(upload_id, user_id)


def store_chunk(user_id: int, upload_id: uuid.UUID, chunk_index: int, data: bytes) -> Receipt:
    """Store one chunk of the person's upload. A chunk already stored must
    be sent again with the same bytes (a 409 otherwise); an index outside
    the upload is a 400."""
    with db.transaction():
        upload = _owned_upload(upload_id, user_id, lock=True)
        if chunk_index < 0 or chunk_index >= upload["chunk_count"]:
            raise refuse(400, "INVALID_CHUNK", "chunk index is outside this upload")
        existing = db.query_one(
            "SELECT body FROM application_report_chunks WHERE upload_id = %s AND chunk_index = %s",
            (upload_id, chunk_index),
        )
        if existing is not None:
            if bytes(existing["body"]) != data:
                raise refuse(409, "CHUNK_CONFLICT", "chunk bytes changed")
        elif upload["report_id"] is not None:
            raise refuse(409, "MISSING_CHUNK", "completed report is missing a chunk")
        else:
            db.execute(
                "INSERT INTO application_report_chunks (upload_id, chunk_index, body) "
                "VALUES (%s, %s, %s)",
                (upload_id, chunk_index, data),
            )
        return receipt(upload_id, user_id)


def complete_upload(user_id: int, upload_id: uuid.UUID) -> Completed:
    """Turn the person's upload into a report once every chunk is stored (a
    409 while any is missing). Completing it again returns the same report."""
    with db.transaction():
        upload = _owned_upload(upload_id, user_id, lock=True)
        if upload["report_id"] is not None:
            existing = db.query_one(
                "SELECT id, created_at FROM application_reports WHERE id = %s",
                (upload["report_id"],),
            )
            assert existing is not None
            return Completed(existing, upload["host"], upload["note"], created=False)
        if _received_chunks(upload_id) != upload["chunk_count"]:
            raise refuse(409, "INCOMPLETE_REPORT", "report chunks are still missing")
        report = db.query_one(
            _INSERT_REPORT, (user_id, upload["url"], upload["host"], upload["note"])
        )
        assert report is not None
        db.execute(
            "UPDATE application_report_uploads SET report_id = %s WHERE id = %s",
            (report["id"], upload_id),
        )
    return Completed(report, upload["host"], upload["note"], created=True)
