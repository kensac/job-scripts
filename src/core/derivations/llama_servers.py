"""Posting embeddings from llama.cpp servers a fleet runs itself.

While the instance's endpoint has no url, a worker that names servers in
JOBTRACKER_EMBEDDING_URLS (llama.cpp's `llama-server --embedding`, a comma
list of server roots) embeds through them: its own GPU and CPU, and servers
on other machines on a private network, such as a laptop that serves only
while its owner is not using it. They must serve the endpoint's model
(core.derivations.embeddings.Endpoint), which names every vector they make.
A server that cannot be reached is ServerUnreachable, which the sweep treats
as absent rather than as a failed posting.

What llama-server gives that an endpoint does not: how many requests it
serves at once (/props), and its tokenizer (/tokenize). So a posting is cut
into chunks of exactly the model's window in tokens and each chunk is
embedded as those tokens; the chunk vectors are averaged weighted by their
token counts, then normalised. Nothing is cut to fit the window.

Model choice for the live instance, on a judged set of 800 production
postings (2026-11-26): for 200 pairs of the same company and title listed by
two different sources, how often each posting's pair is among its ten
nearest; and for 400 postings with one filter's verdict (200 passed, 200
rejected), how many of each one's ten nearest share its verdict.

    model                        pair recall@10   verdict agreement@10
    text-embedding-3-small            0.81               0.72
    nomic-embed-text-v1.5             0.92               0.72

On a Radeon R7 350 (Vulkan) and four CPU threads together it embedded 0.9
postings a second.
"""

from __future__ import annotations

import threading
from collections.abc import Sequence

import requests

from core.derivations.embeddings import (
    CONNECT_SECONDS,
    EMBEDDING_INPUT_CHARS,
    Embedded,
    EmbeddingUnavailable,
    billed_tokens,
    call,
    mean,
    vectors_of,
)
from core.env import env_list

# nomic-embed-text's training window is 2,048 tokens; a chunk leaves room for
# the document prefix and special tokens it is framed with. A server whose
# model has a smaller window refuses the chunk, and the posting fails on it.
CHUNK_TOKENS = 2000


def server_urls() -> list[str]:
    """The llama-server roots this host embeds through; none means the
    instance's endpoint."""
    return [url.rstrip("/") for url in env_list("JOBTRACKER_EMBEDDING_URLS")]


def _post(session: requests.Session, url: str, path: str, body: dict) -> dict:
    return call(session, "POST", f"{url}{path}", json=body)


def slots(session: requests.Session, url: str) -> int:
    """How many requests the server at `url` serves at once (llama-server's
    `-np`), as it reports it, so each machine sets its own."""
    props = call(session, "GET", f"{url}/props", read_seconds=CONNECT_SECONDS)
    total = props.get("total_slots") if isinstance(props, dict) else None
    if not isinstance(total, int) or isinstance(total, bool) or total < 1:
        raise EmbeddingUnavailable(f"embedding server {url} reports no slots")
    return total


_frames: dict[tuple[str, str], tuple[list[int], list[int]]] = {}
_frames_lock = threading.Lock()

# A word to check the frame against: any word the vocabulary holds.
_FRAME_SAMPLE = "posting"


def _tokenize(session: requests.Session, url: str, text: str, special: bool) -> list[int]:
    """`text`'s token ids, with the model's special tokens around them when
    `special`. Special-token strings inside the text ("[SEP]" in a scraped
    page) stay text."""
    body = {"content": text, "add_special": special, "parse_special": False}
    return _post(session, url, "/tokenize", body)["tokens"]


def read_frame(session: requests.Session, url: str, prefix: str) -> tuple[list[int], list[int]]:
    """Reads, checks and keeps the token ids the server at `url` puts before
    and after a document's own when given text: its opening special token
    and `prefix`, and its closing special token. Read from the server, so
    nothing about the model's vocabulary is written here; asked again each
    time the server is (the sweep's probe before each batch), so a server
    restarted with another model is not framed with the old one's ids.
    Raises EmbeddingUnavailable when framing token ids this way would not
    equal the server's own tokenization of the prefixed text (a tokenizer
    that does not split the prefix from the text), so such a server is left
    out rather than fed ids it would not produce."""
    sample = _tokenize(session, url, _FRAME_SAMPLE, special=False)
    whole = _tokenize(session, url, prefix + _FRAME_SAMPLE, special=True)
    bare = _tokenize(session, url, prefix, special=False) if prefix else []
    starts = [
        i for i in range(len(whole) - len(sample), -1, -1) if whole[i : i + len(sample)] == sample
    ]
    if not sample or not starts:
        raise EmbeddingUnavailable(f"embedding server {url} frames the text unexpectedly")
    opening, closing = whole[: starts[0]], whole[starts[0] + len(sample) :]
    if opening[len(opening) - len(bare) :] != bare:
        raise EmbeddingUnavailable(
            f"embedding server {url} does not tokenize the prefix apart from the text"
        )
    with _frames_lock:
        _frames[url, prefix] = (opening, closing)
    return opening, closing


def _frame(session: requests.Session, url: str, prefix: str) -> tuple[list[int], list[int]]:
    with _frames_lock:
        frame = _frames.get((url, prefix))
    return frame if frame is not None else read_frame(session, url, prefix)


def embed_document(session: requests.Session, url: str, prefix: str, text: str) -> Embedded:
    """One posting's vector from the server at `url`: its text tokenized
    once, cut into chunks the model's window holds, each chunk embedded as
    exactly those tokens (framed as the server frames text: the prefix and
    special tokens around them), and the chunk vectors averaged by token
    count, then normalised. Two requests a posting once the server's frame
    is known (read_frame, three more each time it is read); embedding the
    tokens rather than text made from them again means what is embedded is
    the posting's own tokenization (turning a chunk back into text and that
    text back into tokens changed 2 of 200 postings' tokens, 2026-11-26)."""
    text = text[:EMBEDDING_INPUT_CHARS]
    tokens: Sequence[int] = _tokenize(session, url, text, special=False)
    spans = [tokens[s : s + CHUNK_TOKENS] for s in range(0, len(tokens), CHUNK_TOKENS)] or [[]]
    opening, closing = _frame(session, url, prefix)
    inputs = [[*opening, *span, *closing] for span in spans]
    body = _post(session, url, "/v1/embeddings", {"input": inputs})
    vectors = vectors_of(body, len(spans))
    billed = billed_tokens(body)
    return Embedded(
        mean(vectors, [max(1, len(span)) for span in spans]),
        len(spans),
        billed if billed is not None else sum(map(len, inputs)),
    )
