"""Store complete resume text as ordered, immutable parts.

A version is written in one of two ways: all at once from text the server
already holds (`store_text`, a PDF read at upload), or part by part as a
client sends it (`start_version`, `store_part`, then `complete_version`).
Either way it becomes ready only once every part is stored, and a ready
version never changes.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable

from api import db
from api.problem import refuse

TEXT_PART_CHARS = 32_768


def start_version(user_id: int) -> uuid.UUID:
    """A new, empty version of the person's resume text, not yet ready."""
    version_id = uuid.uuid4()
    db.execute(
        "INSERT INTO resume_text_versions (id, user_id) VALUES (%s, %s)",
        (version_id, user_id),
    )
    return version_id


def _insert_part(version_id: uuid.UUID, index: int, text: str) -> None:
    db.execute(
        "INSERT INTO resume_text_parts (version_id, part_index, text) VALUES (%s, %s, %s)",
        (version_id, index, text),
    )


def _mark_ready(version_id: uuid.UUID, chars: int, part_count: int) -> None:
    db.execute(
        "UPDATE resume_text_versions SET ready = TRUE, chars = %s, part_count = %s WHERE id = %s",
        (chars, part_count, version_id),
    )


def store_text(
    user_id: int, fragments: Iterable[str], *, allow_blank: bool = False
) -> tuple[uuid.UUID, int]:
    """Store the text, in order, as a new ready version of parts of
    TEXT_PART_CHARS each (the last may be shorter). Returns the version id and
    its length in characters. Refuses text with nothing but whitespace unless
    `allow_blank`."""
    version_id = start_version(user_id)
    buffer = ""
    chars = 0
    index = 0
    has_text = False
    for fragment in fragments:
        has_text = has_text or bool(fragment.strip())
        chars += len(fragment)
        offset = 0
        while offset < len(fragment):
            take = min(TEXT_PART_CHARS - len(buffer), len(fragment) - offset)
            buffer += fragment[offset : offset + take]
            offset += take
            if len(buffer) == TEXT_PART_CHARS:
                _insert_part(version_id, index, buffer)
                index += 1
                buffer = ""
    if buffer:
        _insert_part(version_id, index, buffer)
        index += 1
    if not has_text and not allow_blank:
        raise ValueError("that PDF has no extractable text")
    _mark_ready(version_id, chars, index)
    return version_id, chars


def store_part(version_id: uuid.UUID, user_id: int, index: int, text: str) -> None:
    """Store one part a client sent, under the version's row lock.

    A part already stored with the same text is a retry and succeeds, even
    once the version is complete; different text at a stored index is
    refused, and a new part is refused once the version is complete.
    """
    with db.transaction():
        version = lock_version(version_id, user_id)
        if version is None:
            raise refuse(404, "NOT_FOUND", "unknown text version")
        old = db.query_one(
            "SELECT text FROM resume_text_parts WHERE version_id = %s AND part_index = %s",
            (version_id, index),
        )
        if old is not None:
            if old["text"] != text:
                raise refuse(409, "PART_CHANGED", "this part already has different text")
            return
        if version["ready"]:
            raise refuse(409, "VERSION_COMPLETE", "this text version is complete")
        _insert_part(version_id, index, text)


def lock_version(version_id: uuid.UUID, user_id: int) -> dict | None:
    """The person's version (`ready`, `chars`, `part_count`), locked for the
    transaction so no part lands while it completes; None when it is not
    theirs."""
    return db.query_one(
        "SELECT ready, chars, part_count FROM resume_text_versions "
        "WHERE id = %s AND user_id = %s FOR UPDATE",
        (version_id, user_id),
    )


def complete_version(version_id: uuid.UUID, part_count: int, chars: int) -> None:
    """Make a version the client sent ready, once its parts are exactly
    `part_count` in a row from 0 holding `chars` characters. Runs inside the
    caller's transaction, with the version locked (`lock_version`)."""
    parts = db.query_one(
        "SELECT count(*) AS n, min(part_index) AS first, max(part_index) AS last, "
        "coalesce(sum(length(text)), 0) AS chars FROM resume_text_parts "
        "WHERE version_id = %s",
        (version_id,),
    )
    if (
        parts is None
        or parts["n"] != part_count
        or parts["first"] != 0
        or parts["last"] != part_count - 1
        or parts["chars"] != chars
    ):
        raise refuse(409, "TEXT_INCOMPLETE", "send every text part before saving")
    _mark_ready(version_id, chars, part_count)


def text_prefix(version_id: uuid.UUID, max_chars: int) -> str:
    """The version's first `max_chars` characters, reading only the parts
    they span."""
    parts: list[str] = []
    remaining = max_chars
    index = 0
    while remaining > 0:
        row = db.query_one(
            "SELECT text FROM resume_text_parts WHERE version_id = %s AND part_index = %s",
            (version_id, index),
        )
        if row is None:
            break
        part = row["text"][:remaining]
        parts.append(part)
        remaining -= len(part)
        index += 1
    return "".join(parts)
