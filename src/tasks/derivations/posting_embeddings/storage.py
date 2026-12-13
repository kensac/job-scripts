"""The writes to posting_embeddings, embedding_models and the call ledger.

The one writer of posting_embeddings: a module that needs a vector gone
calls `remove_read_from` here rather than deleting it."""

from __future__ import annotations

from typing import Any

from psycopg import Connection

from api import db, model_calls
from core.derivations.embeddings import Embedded, EmbeddingUnavailable, Endpoint
from tasks.derivations.posting_embeddings.batches import PostingToEmbed

PURPOSE = "embedding"


def vector_row(posting: PostingToEmbed, embedded: Embedded, model: str) -> dict[str, Any]:
    """The row `store` writes for a posting's vector."""
    return {
        "url": posting.url,
        "embedding": str(embedded.vector),
        "width": len(embedded.vector),
        "model": model,
        "hash": posting.content_hash,
        "row_id": posting.content_row_id,
        "profiled_at": posting.profiled_at,
    }


def call(task_id: int, model: str, embedded: Embedded, duration_ms: int) -> model_calls.Call:
    """A posting's embeddings request, for the ledger: priced like any model
    call (core.pricing), so a paid endpoint's spend is counted and a server
    the fleet runs is priced at what its owner set."""
    tokens = embedded.tokens
    return model_calls.Call(
        purpose=PURPOSE,
        model=model,
        payer=model_calls.FLEET,
        key_source="server",
        usage={"prompt_tokens": tokens, "completion_tokens": 0, "total_tokens": tokens},
        task_id=task_id,
        duration_ms=duration_ms,
    )


def register(endpoint: Endpoint, widths: set[int]) -> None:
    """Records the width and document prefix of the endpoint's model from its
    first vectors, and refuses vectors that disagree with what is recorded: a
    model that changed width or prefix under the same name would put two
    spaces under one name, and every comparison between them is meaningless.
    Naming the model differently re-embeds instead."""
    if len(widths) != 1:
        raise EmbeddingUnavailable(f"{endpoint.model} returned vectors of widths {sorted(widths)}")
    (width,) = widths
    db.execute(
        "INSERT INTO embedding_models (model, dimensions, document_prefix) "
        "VALUES (%s, %s, %s) ON CONFLICT (model) DO NOTHING",
        (endpoint.model, width, endpoint.document_prefix),
    )
    known = db.query_one(
        "SELECT dimensions, document_prefix FROM embedding_models WHERE model = %s",
        (endpoint.model,),
    )
    assert known is not None
    if known["dimensions"] != width or known["document_prefix"] != endpoint.document_prefix:
        raise EmbeddingUnavailable(
            f"{endpoint.model} was first embedded {known['dimensions']} wide with the document "
            f"prefix {known['document_prefix']!r}, and now gives {width} with "
            f"{endpoint.document_prefix!r}: name the model differently to embed again"
        )


def store(endpoint: Endpoint, rows: list[dict[str, Any]], calls: list[model_calls.Call]) -> int:
    """Records the requests that made `rows`, then (refused when the model
    disagrees with its record, `register`) upserts the vectors, never
    over one of the same model computed from a newer page. A vector of
    another model is replaced whatever its page: the endpoint's model is the
    one every reader compares."""
    # The requests were made whatever becomes of their vectors.
    model_calls.record(calls)
    register(endpoint, {row["width"] for row in rows})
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
        WHERE posting_embeddings.model <> EXCLUDED.model
           OR posting_embeddings.content_row_id IS NULL
           OR posting_embeddings.content_row_id <= EXCLUDED.content_row_id
           -- A stored id that names no page_texts row is not newer than
           -- anything: on 2026-10-18, 6,223 vectors held ids from before page
           -- text moved tables (#843, #930), above their posting's current id.
           OR NOT EXISTS (
               SELECT 1 FROM page_texts p WHERE p.id = posting_embeddings.content_row_id
           )
        """,
        (db.jsonb(rows),),
    )


def restamp(model: str, postings: list[PostingToEmbed]) -> int:
    """Postings whose embedded text did not change take their new page and
    profile, keeping their vector of `model`."""
    rows = [
        {"url": p.url, "row_id": p.content_row_id, "profiled_at": p.profiled_at} for p in postings
    ]
    return db.execute_count(
        """
        UPDATE posting_embeddings e SET content_row_id = r.row_id, profiled_at = r.profiled_at
        FROM jsonb_to_recordset(%s) AS r(url text, row_id bigint, profiled_at timestamptz)
        WHERE e.url = r.url AND e.model = %s
        """,
        (db.jsonb(rows), model),
    )


def remove_read_from(fetch_ids: list[int], conn: Connection[dict[str, Any]]) -> int:
    """Removes the vectors embedded from these page fetches, in the caller's
    transaction: a fetch found not to be its posting's text
    (tasks.page_text_judging) leaves the posting to be embedded again from its
    own text, or unembedded when it has none. The vectors removed."""
    return conn.execute(
        "DELETE FROM posting_embeddings e USING page_fetches f "
        "WHERE f.id = ANY(%s) AND e.url = f.url AND e.content_row_id = f.id",
        (fetch_ids,),
    ).rowcount
