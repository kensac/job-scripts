"""Published form tables for the extension's table reader.

A form table (extension/adapters/tables/<system>.json, format in
extension/adapters/table-format.js) says where the reader runs and which
controls take which profile facts. The extension ships a copy of every table
and runs from that copy; a table published here wins when the extension can
fetch and verify it, so a site that changed its form is fixed by a publish
rather than a browser release.

The table is data the reader interprets, not code, but it does decide what
the extension touches on a page, so this channel is for a self-hosted or
developer-mode install, not the Chrome Web Store, whose policy treats a
behaviour-driving config as remote logic.

The format has one definition, the extension's `tableProblems`. The publisher
(tools/publish_tables.py) runs it before writing, and the extension runs it
again on every table it fetches, so a table its build cannot read falls back
to the bundled one. The API checks only what it keys and serves by: an
object whose `system` is the id it is published under.

Publishing keeps history: each publish is a row and the one enabled row per
system is served. Publishing an earlier table again re-enables its row. The
revision chains the digests of the chunks the table is served in.
"""

from __future__ import annotations

import base64
import hashlib
import json
import re
from typing import Any

from pydantic import BaseModel

from api import db

SCHEMA_VERSION = 1
CHUNK_BYTES = 64 * 1024
# A table is a page of selectors; one past this is not a form table.
MAX_TABLE_BYTES = 1024 * 1024
DIGEST_ALGORITHM = "chunk-chain-sha256"
_SEED = bytes(32)
_DOMAIN = b"form-table-chunk-v1\0"
SYSTEM = re.compile(r"^[a-z0-9]+$")


class TableManifest(BaseModel):
    """What the extension fetches first: the published revision and how many
    chunks carry it."""

    schema_version: int = SCHEMA_VERSION
    system: str
    revision: str
    max_age_seconds: int
    digest_algorithm: str = DIGEST_ALGORITHM
    chunk_count: int


class TableChunk(BaseModel):
    """One part of a published table's canonical bytes, base64-encoded."""

    schema_version: int = SCHEMA_VERSION
    system: str
    revision: str
    index: int
    payload: str


def canonical(body: dict[str, Any]) -> bytes:
    return json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def chunks_of(raw: bytes) -> list[bytes]:
    return [raw[start : start + CHUNK_BYTES] for start in range(0, len(raw), CHUNK_BYTES)]


def advance_digest(previous: bytes, index: int, chunk: bytes) -> bytes:
    """Bind each chunk's position, length and bytes into a rolling digest."""
    return hashlib.sha256(
        _DOMAIN
        + previous
        + index.to_bytes(8, "big")
        + len(chunk).to_bytes(8, "big")
        + hashlib.sha256(chunk).digest()
    ).digest()


def revision_of(raw: bytes) -> str:
    digest = _SEED
    for index, chunk in enumerate(chunks_of(raw)):
        digest = advance_digest(digest, index, chunk)
    return digest.hex()


def validate(system: str, body: Any) -> bytes:
    """The table's canonical bytes, or ValueError when it is not a table
    published under `system`. The format itself is the extension's to check
    (see the module docstring)."""
    if not SYSTEM.fullmatch(system):
        raise ValueError("a system id is lowercase letters and digits")
    if not isinstance(body, dict):
        raise ValueError("a table is an object")
    if body.get("system") != system:
        raise ValueError(f"the table's system must be {system!r}")
    raw = canonical(body)
    if len(raw) > MAX_TABLE_BYTES:
        raise ValueError(f"a table is at most {MAX_TABLE_BYTES:,} bytes")
    return raw


def publish(system: str, body: Any, published_by: str | None) -> str:
    """Make `body` the served table for `system`; returns its revision."""
    raw = validate(system, body)
    revision = revision_of(raw)
    with db.transaction():
        # One publish per system at a time, so two cannot both leave theirs enabled.
        db.query_one("SELECT pg_advisory_xact_lock(hashtext('extension_table:' || %s))", (system,))
        db.execute(
            "UPDATE extension_tables SET enabled = FALSE "
            "WHERE system = %s AND enabled AND revision <> %s",
            (system, revision),
        )
        db.execute(
            "INSERT INTO extension_tables (system, revision, body, published_by, enabled) "
            "VALUES (%s, %s, %s, %s, TRUE) "
            "ON CONFLICT (system, revision) DO UPDATE SET enabled = TRUE, "
            "published_at = now(), published_by = EXCLUDED.published_by",
            (system, revision, raw, published_by),
        )
    return revision


def manifest(system: str, max_age_seconds: int) -> TableManifest | None:
    row = db.query_one(
        "SELECT revision, octet_length(body) AS bytes FROM extension_tables "
        "WHERE system = %s AND enabled",
        (system,),
    )
    if row is None:
        return None
    return TableManifest(
        system=system,
        revision=row["revision"],
        max_age_seconds=max_age_seconds,
        chunk_count=max(1, -(-row["bytes"] // CHUNK_BYTES)),
    )


def chunk(system: str, revision: str, index: int) -> TableChunk | None:
    """A chunk of any revision ever published, current or not, so a refresh
    finishes when a publish lands between its manifest and its chunks."""
    row = db.query_one(
        "SELECT substring(body FROM %s FOR %s) AS part, octet_length(body) AS bytes "
        "FROM extension_tables WHERE system = %s AND revision = %s",
        (index * CHUNK_BYTES + 1, CHUNK_BYTES, system, revision),
    )
    if row is None or index * CHUNK_BYTES >= max(row["bytes"], 1):
        return None
    return TableChunk(
        system=system,
        revision=revision,
        index=index,
        payload=base64.b64encode(bytes(row["part"])).decode("ascii"),
    )
