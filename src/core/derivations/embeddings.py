"""A posting embedding: the endpoint it is asked of, what is sent, and the
vector that comes back.

An instance embeds through one OpenAI-compatible embeddings endpoint
(`Endpoint`, the app_config key `embedding_endpoint`): llama.cpp's
llama-server, Ollama, OpenAI and other servers all answer
POST {url}/embeddings. A fleet may instead name llama-server hosts per worker
(core.derivations.llama_servers). Either way every vector is stored under the
endpoint's model name, and a vector is as wide as the model makes it: the
first response a model gives sets its width (embedding_models), so vectors of
two models are never compared and a changed model re-embeds rather than
mixing spaces.
"""

from __future__ import annotations

import math
import os
from collections.abc import Sequence
from dataclasses import dataclass
from http import HTTPStatus
from typing import Any

import requests
from pydantic import BaseModel, ConfigDict, PositiveInt, model_validator

# The same window the requirements extraction reads, and for the same reason:
# past it a page is boilerplate (similar-role lists, cookie notices, EEO text),
# which is exactly the content that would make two unrelated postings on the
# same applicant-tracking system look alike.
EMBEDDING_INPUT_CHARS = 20000

# The task kind that embeds postings, named here so the claim rule, the
# schedule and the handler agree on it.
KIND = "embed_postings"

# A long posting is a few chunks, each a second or two on the slowest server;
# this bounds one request, not the run.
TIMEOUT_SECONDS = 300

# A server on the LAN or a private network connects, and answers a probe, in
# milliseconds; one that has not in this long is not there (a laptop asleep
# drops packets rather than refusing them).
CONNECT_SECONDS = 5

# The characters of one chunk sent to an endpoint, which gives no tokenizer to
# count by. Postings averaged 4.9 characters a token (5.5 KB a page against
# 1,132 tokens a posting, 2026-11-26), and dense text (urls, code, lists of
# tools) reads nearer 3, so 6,000 characters stays inside the 2,048-token
# window of the smallest common embedding models (nomic-embed-text) with room
# for a document prefix. A model with a larger window takes a larger chunk.
DEFAULT_CHUNK_CHARS = 6000


class Endpoint(BaseModel):
    """The instance's embedding endpoint. `url` is the base an OpenAI client
    takes (`https://api.openai.com/v1`, `http://localhost:11434/v1`), blank
    when only fleet servers embed (core.derivations.llama_servers). `model`
    names what is embedded with, and is stored on every vector: a new name
    re-embeds every posting. `document_prefix` is prepended to every text, for
    models trained with one (nomic-embed-text's `search_document: `); it is
    part of how the model's vectors were made, so it is recorded with the
    model's width and cannot change under the same name."""

    model_config = ConfigDict(strict=True, extra="forbid")

    url: str = ""
    model: str = ""
    document_prefix: str = ""
    chunk_chars: PositiveInt = DEFAULT_CHUNK_CHARS

    @model_validator(mode="after")
    def _complete(self) -> Endpoint:
        url = self.url.strip()
        if url and not url.startswith(("http://", "https://")):
            raise ValueError("url takes an http:// or https:// address")
        if url and not self.model.strip():
            raise ValueError("an endpoint url needs the model it serves")
        if self.model != self.model.strip():
            raise ValueError("model takes no surrounding spaces")
        return self

    @property
    def base(self) -> str:
        return self.url.strip().rstrip("/")


class EmbeddingUnavailable(RuntimeError):
    pass


class ServerUnreachable(EmbeddingUnavailable):
    """The server is not there, or not ready: refused, reset, unresolvable,
    not connecting, cut off mid-response, or still loading its model (503).
    Says nothing about the posting."""


@dataclass(frozen=True)
class Embedded:
    """One posting's vector, the chunks it was made of, and the tokens its
    embeddings request was billed (None when the server did not say)."""

    vector: list[float]
    chunks: int
    tokens: int | None


def call(
    session: requests.Session,
    method: str,
    url: str,
    read_seconds: float = TIMEOUT_SECONDS,
    **kwargs: Any,
) -> Any:
    """One request, its JSON answer, with failures sorted into a server not
    being there (ServerUnreachable) and everything else."""
    try:
        response = session.request(method, url, timeout=(CONNECT_SECONDS, read_seconds), **kwargs)
        # Not ready, or a rate limit: the server pushing back says nothing
        # about the posting, which goes back to wait for the next batch.
        if response.status_code in (
            HTTPStatus.SERVICE_UNAVAILABLE,
            HTTPStatus.TOO_MANY_REQUESTS,
        ):
            raise ServerUnreachable(
                f"embedding server {url} is not taking requests ({response.status_code})"
            )
        response.raise_for_status()
        return response.json()
    except (requests.ConnectionError, requests.exceptions.ChunkedEncodingError) as exc:
        # Refused, reset, unresolvable, not connected within CONNECT_SECONDS
        # (ConnectTimeout is a ConnectionError), or cut off mid-response. A
        # read timeout is not here: one long page outlasting a request says
        # nothing about the server, and is that page's error.
        raise ServerUnreachable(f"embedding server {url} cannot be reached") from exc
    except (requests.RequestException, ValueError) as exc:
        raise EmbeddingUnavailable(f"embedding request to {url} failed") from exc


def vectors_of(body: Any, expected: int) -> list[list[float]]:
    """The vectors of an OpenAI-shaped embeddings answer, in input order,
    refused unless there are `expected` of one width, every component a
    finite number."""
    data = body.get("data") if isinstance(body, dict) else None
    if not isinstance(data, list) or len(data) != expected:
        raise EmbeddingUnavailable("embedding server returned another number of vectors")
    try:
        vectors = [item["embedding"] for item in sorted(data, key=lambda item: item["index"])]
    except (KeyError, TypeError) as exc:
        raise EmbeddingUnavailable("embedding server returned an unreadable answer") from exc
    width = len(vectors[0]) if vectors and isinstance(vectors[0], list) else 0
    if not width or any(
        not isinstance(v, list)
        or len(v) != width
        or any(isinstance(x, bool) or not isinstance(x, (int, float)) for x in v)
        for v in vectors
    ):
        raise EmbeddingUnavailable("embedding server returned vectors of mixed or no width")
    return vectors


def billed_tokens(body: Any) -> int | None:
    """The input tokens an answer says it was billed for."""
    usage = body.get("usage") if isinstance(body, dict) else None
    tokens = usage.get("prompt_tokens") if isinstance(usage, dict) else None
    return tokens if isinstance(tokens, int) and not isinstance(tokens, bool) else None


def mean(vectors: Sequence[Sequence[float]], weights: Sequence[int]) -> list[float]:
    """The weighted mean of chunk vectors, normalised, so a posting is one
    unit vector however many chunks it took."""
    width = len(vectors[0])
    total = [sum(w * v[d] for w, v in zip(weights, vectors, strict=True)) for d in range(width)]
    norm = math.sqrt(sum(x * x for x in total))
    if not norm or not math.isfinite(norm):
        raise EmbeddingUnavailable("embedding server returned a zero or non-finite vector")
    return [x / norm for x in total]


def chunks(text: str, size: int) -> list[str]:
    """`text` in pieces of at most `size` characters, each cut at the last
    space in its second half when there is one (the space dropped), so a
    word is rarely split; at least one piece."""
    pieces: list[str] = []
    while len(text) > size:
        space = text.rfind(" ", size // 2, size + 1)
        if space >= 0:
            pieces.append(text[:space])
            text = text[space + 1 :]
        else:
            pieces.append(text[:size])
            text = text[size:]
    # A remainder of exactly `size + 1` characters ending in a space leaves
    # nothing after the cut; an empty piece would be embedded and averaged in.
    return [*pieces, text] if text or not pieces else pieces


def api_key() -> str:
    """The endpoint's key, sent as a bearer token, for an endpoint that wants
    one (OpenAI's does, a local server does not). A secret, so the host's
    environment holds it, never a setting an admin page shows."""
    return os.environ.get("JOBTRACKER_EMBEDDING_API_KEY", "").strip()


def embed_text(session: requests.Session, endpoint: Endpoint, text: str) -> Embedded:
    """One posting's vector from `endpoint`: its text, up to
    EMBEDDING_INPUT_CHARS, in chunks of `chunk_chars` with the document
    prefix before each, embedded in one request; the chunk vectors averaged
    by their length, then normalised."""
    pieces = chunks(text[:EMBEDDING_INPUT_CHARS], endpoint.chunk_chars)
    key = api_key()
    body = call(
        session,
        "POST",
        f"{endpoint.base}/embeddings",
        json={"model": endpoint.model, "input": [endpoint.document_prefix + p for p in pieces]},
        headers={"Authorization": f"Bearer {key}"} if key else {},
    )
    vectors = vectors_of(body, len(pieces))
    return Embedded(
        mean(vectors, [max(1, len(p)) for p in pieces]), len(pieces), billed_tokens(body)
    )
