"""The writes to posting_embeddings."""

from __future__ import annotations

from typing import Any

from api import db
from core.derivations.local_embeddings import LOCAL_EMBEDDING_MODEL
from tasks.derivations.local_embeddings.batches import PostingToEmbed


def vector_row(posting: PostingToEmbed, vector: list[float]) -> dict[str, Any]:
    """The row `store` writes for a posting's vector."""
    return {
        "url": posting.url,
        "embedding": str(vector),
        "model": LOCAL_EMBEDDING_MODEL,
        "hash": posting.content_hash,
        "row_id": posting.content_row_id,
        "profiled_at": posting.profiled_at,
    }


def store(rows: list[dict[str, Any]]) -> int:
    """Upserts vectors, never over one computed from a newer page, the guard
    job_embeddings' writer keeps (tasks.derivations.embeddings._store)."""
    return db.execute_count(
        """
        INSERT INTO posting_embeddings
            (url, embedding, model, content_hash, content_row_id, profiled_at)
        SELECT r.url, r.embedding::halfvec, r.model, r.hash, r.row_id, r.profiled_at
        FROM jsonb_to_recordset(%s) AS r(
            url text, embedding text, model text, hash text, row_id bigint,
            profiled_at timestamptz
        )
        ON CONFLICT (url) DO UPDATE SET
            embedding = EXCLUDED.embedding, model = EXCLUDED.model,
            content_hash = EXCLUDED.content_hash,
            content_row_id = EXCLUDED.content_row_id,
            profiled_at = EXCLUDED.profiled_at,
            created_at = now()
        WHERE posting_embeddings.content_row_id IS NULL
           OR posting_embeddings.content_row_id <= EXCLUDED.content_row_id
           OR NOT EXISTS (
               SELECT 1 FROM page_texts p WHERE p.id = posting_embeddings.content_row_id
           )
        """,
        (db.jsonb(rows),),
    )


def restamp(postings: list[PostingToEmbed]) -> int:
    """Postings whose embedded text did not change take their new page and
    profile, keeping their vector."""
    rows = [
        {"url": p.url, "row_id": p.content_row_id, "profiled_at": p.profiled_at} for p in postings
    ]
    return db.execute_count(
        """
        UPDATE posting_embeddings e SET content_row_id = r.row_id, profiled_at = r.profiled_at
        FROM jsonb_to_recordset(%s) AS r(url text, row_id bigint, profiled_at timestamptz)
        WHERE e.url = r.url
        """,
        (db.jsonb(rows),),
    )
