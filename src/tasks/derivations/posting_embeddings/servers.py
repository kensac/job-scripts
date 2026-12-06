"""Embedding a batch on every server this host embeds through.

A server is one of the llama-servers this host names (each with the slots it
reports), or the instance's endpoint. Each gets one thread per slot. A server
that goes down hands back every posting it held and takes no more; one that
errors on a posting hands it to a server that has not tried it.
"""

from __future__ import annotations

import collections
import dataclasses
import functools
import logging
import queue
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Literal

import requests

from api import model_calls, telemetry
from core.derivations import embeddings, llama_servers
from core.derivations.embeddings import (
    Embedded,
    EmbeddingUnavailable,
    Endpoint,
    ServerUnreachable,
)
from tasks.derivations.posting_embeddings import storage
from tasks.derivations.posting_embeddings.batches import PostingToEmbed
from tasks.runtime import cancelled, set_progress

logger = logging.getLogger(__name__)

# Postings written per statement, so a run that stops part way keeps what it
# embedded and progress moves as it goes.
_WRITE_EVERY = 50

# Requests in flight to an instance endpoint, which reports no slots. Four
# requests of a posting each, about half a second apiece, is under 500 a
# minute: inside OpenAI's first-tier rate limit for its embedding models
# (3,000 requests a minute), and a local server queues what it cannot run at
# once rather than refusing it.
ENDPOINT_SLOTS = 4

_sessions = threading.local()


def _session() -> requests.Session:
    session = getattr(_sessions, "session", None)
    if session is None:
        session = _sessions.session = requests.Session()
    return session


@dataclasses.dataclass(frozen=True)
class Server:
    """Where postings are embedded: its name (a url, for progress), how many
    requests it takes at once, and how it embeds one posting's text."""

    name: str
    slots: int
    embed: Callable[[requests.Session, str], Embedded]


def endpoint_server(endpoint: Endpoint) -> Server:
    return Server(endpoint.base, ENDPOINT_SLOTS, functools.partial(_endpoint, endpoint))


def _probe(url: str, prefix: str) -> int | None:
    """The server's slots, having read its frame afresh (read_frame), or None
    when it does not answer or cannot be framed."""
    try:
        count = llama_servers.slots(_session(), url)
        llama_servers.read_frame(_session(), url, prefix)
        return count
    except EmbeddingUnavailable:
        logger.warning("embedding server %s is not available", url, exc_info=True)
        return None


def _endpoint(endpoint: Endpoint, session: requests.Session, text: str) -> Embedded:
    return embeddings.embed_text(session, endpoint, text)


def _llama(url: str, prefix: str, session: requests.Session, text: str) -> Embedded:
    return llama_servers.embed_document(session, url, prefix, text)


def answering(urls: list[str], prefix: str) -> tuple[dict[str, Server], list[str]]:
    """The llama-servers that answer, and the ones that do not, all asked at
    once so an absent one costs one connect timeout."""
    with ThreadPoolExecutor(len(urls)) as pool:
        answers = dict(
            zip(urls, pool.map(functools.partial(_probe, prefix=prefix), urls), strict=True)
        )
    ready = {
        url: Server(url, n, functools.partial(_llama, url, prefix))
        for url, n in answers.items()
        if n is not None
    }
    return ready, [url for url, n in answers.items() if n is None]


class _WorkQueue:
    """The postings of a batch not yet with a server. A server's thread takes
    the first posting its server has not already tried, and waits while there
    is none; a server that has gone takes nothing more."""

    def __init__(self, postings: list[PostingToEmbed]):
        self._waiting = collections.deque(postings)
        self._gone: set[str] = set()
        self._stopped = False
        self._changed = threading.Condition()

    def take(self, server: str) -> PostingToEmbed | None:
        with self._changed:
            while True:
                if self._stopped or server in self._gone:
                    return None
                for i, posting in enumerate(self._waiting):
                    if server not in posting.tried:
                        del self._waiting[i]
                        return posting
                self._changed.wait()

    def give(self, posting: PostingToEmbed) -> None:
        with self._changed:
            self._waiting.append(posting)
            self._changed.notify_all()

    def retire(self, server: str, live: set[str]) -> list[PostingToEmbed]:
        """Retires `server`; returns, and drops, the waiting postings no
        server in `live` is left to try."""
        with self._changed:
            self._gone.add(server)
            stranded = [p for p in self._waiting if live <= p.tried]
            self._waiting = collections.deque(p for p in self._waiting if not live <= p.tried)
            self._changed.notify_all()
            return stranded

    def stop(self) -> None:
        with self._changed:
            self._stopped = True
            self._waiting.clear()
            self._changed.notify_all()


# What a server thread reports: a vector (with the request's milliseconds), an
# error on one posting, its server going down while holding a posting, or the
# thread ending.
_Outcome = Literal["stored", "error", "downed", "stopped"]


@dataclasses.dataclass(frozen=True)
class BatchOutcome:
    """What embedding a batch did: rows written, the urls of the postings
    that failed, the postings set aside for the next batch, and the servers
    that stopped answering during it, in the order they did."""

    written: int
    failed: set[str]
    set_aside: list[PostingToEmbed]
    downed: list[str]


def embed_batch(
    task_id: int,
    endpoint: Endpoint,
    servers: dict[str, Server],
    postings: list[PostingToEmbed],
    batch_number: int,
    written_before: int,
) -> BatchOutcome:
    """Every posting through every server, one thread per server slot, stored
    as the vectors land. A posting fails if it errored on every server still
    answering, or was in flight on two servers that went down (a page that
    crashes or outlasts a server); it is set aside if no server that had not
    tried it was left. A failed posting is skipped for the rest of the run
    and tried again on the walk's next pass, so no guess about whose fault it
    was outlasts the pass; a set-aside one goes into the next batch.

    The batch ends when every posting is stored or failed, or when every
    thread has stopped, so a vector computed before its server went down is
    still stored, and each request that made one is recorded in the call
    ledger with it. Vectors are stored under `endpoint`'s model.
    `batch_number` and `written_before` (this run's earlier batches) label
    progress."""
    for posting in postings:
        posting.tried, posting.downed = set(), set()
    work = _WorkQueue(postings)
    results: queue.Queue[tuple[_Outcome, str, PostingToEmbed | None, Any]] = queue.Queue()

    def serve(server: str) -> None:
        # Two requests a posting to our own servers: the task's span stands
        # for them (docs/agents/observability.md).
        try:
            with telemetry.untraced():
                while (posting := work.take(server)) is not None:
                    try:
                        started = time.monotonic()
                        embedded = servers[server].embed(_session(), posting.text)
                        took = round((time.monotonic() - started) * 1000)
                    except ServerUnreachable:
                        logger.warning(
                            "embedding server %s stopped answering", server, exc_info=True
                        )
                        results.put(("downed", server, posting, None))
                        return
                    except Exception:
                        logger.warning(
                            "embedding %s failed on %s", posting.url, server, exc_info=True
                        )
                        results.put(("error", server, posting, None))
                    else:
                        results.put(("stored", server, posting, (embedded, took)))
        finally:
            results.put(("stopped", server, None, None))

    threads = sum(s.slots for s in servers.values())
    for server in servers.values():
        for _ in range(server.slots):
            threading.Thread(target=serve, args=(server.name,), daemon=True).start()
    live = set(servers)
    downed: list[str] = []
    written, seen = 0, 0
    pending: list[dict[str, Any]] = []
    calls: list[model_calls.Call] = []
    stored: set[str] = set()
    settled: set[str] = set()
    failed: set[str] = set()

    def leave(server: str) -> None:
        if server not in live:
            return
        live.discard(server)
        downed.append(server)
        for posting in work.retire(server, live):
            settle_untried(posting)

    def settle_untried(posting: PostingToEmbed) -> None:
        """A posting no server still answering has left to try: failed if
        one errored on it, otherwise only left for a later batch."""
        if posting.tried - posting.downed:
            failed.add(posting.url)
        settled.add(posting.url)

    def hand_back(posting: PostingToEmbed) -> None:
        if live - posting.tried:
            work.give(posting)
        else:
            settle_untried(posting)

    try:
        while threads and len(settled) < len(postings):
            outcome, server, posting, result = results.get()
            if outcome == "stopped":
                threads -= 1
                continue
            assert posting is not None
            seen += 1
            posting.tried.add(server)
            if outcome == "stored":
                vector, took = result
                pending.append(storage.vector_row(posting, vector, endpoint.model))
                calls.append(storage.call(task_id, endpoint.model, vector, took))
                stored.add(posting.url)
                settled.add(posting.url)
            elif outcome == "error":
                hand_back(posting)
            else:
                posting.downed.add(server)
                leave(server)
                if len(posting.downed) > 1:
                    failed.add(posting.url)
                    settled.add(posting.url)
                else:
                    hand_back(posting)
            if len(pending) >= _WRITE_EVERY:
                # Taken out before the write: store records the calls first,
                # so a write that then fails must not leave them for the
                # `finally` to record again.
                rows, made = pending, calls
                pending, calls = [], []
                written += storage.store(endpoint, rows, made)
                set_progress(
                    task_id,
                    len(settled),
                    len(postings),
                    f"batch {batch_number}: {len(settled)} of {len(postings)}; "
                    f"embedded {written_before + written} this run",
                )
            if seen % _WRITE_EVERY == 0 and cancelled(task_id):
                break
    finally:
        work.stop()
        if pending:
            written += storage.store(endpoint, pending, calls)
    set_aside = [p for p in postings if p.url not in stored and p.url not in failed]
    return BatchOutcome(written=written, failed=failed, set_aside=set_aside, downed=downed)
