"""Embedding a batch on every server this host names that answers.

Each server gets one thread per slot it reports. A server that goes down
hands back every posting it held and takes no more; one that errors on a
posting hands it to a server that has not tried it.
"""

from __future__ import annotations

import collections
import dataclasses
import logging
import queue
import threading
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Literal

import requests

from api import telemetry
from core.derivations.local_embeddings import (
    EmbeddingUnavailable,
    ServerUnreachable,
    embed_document,
    read_frame,
    slots,
)
from tasks.derivations.local_embeddings import storage
from tasks.derivations.local_embeddings.batches import PostingToEmbed
from tasks.runtime import cancelled, set_progress

logger = logging.getLogger(__name__)

# Postings written per statement, so a run that stops part way keeps what it
# embedded and progress moves as it goes.
_WRITE_EVERY = 50

_sessions = threading.local()


def _session() -> requests.Session:
    session = getattr(_sessions, "session", None)
    if session is None:
        session = _sessions.session = requests.Session()
    return session


def _probe(url: str) -> int | None:
    """The server's slots, having read its frame afresh (read_frame), or None
    when it does not answer or cannot be framed."""
    try:
        count = slots(_session(), url)
        read_frame(_session(), url)
        return count
    except EmbeddingUnavailable:
        logger.warning("embedding server %s is not available", url, exc_info=True)
        return None


def answering(urls: list[str]) -> tuple[dict[str, int], list[str]]:
    """The servers that answer, with their slots, and the ones that do not,
    all asked at once so an absent one costs one connect timeout."""
    with ThreadPoolExecutor(len(urls)) as pool:
        answers = dict(zip(urls, pool.map(_probe, urls), strict=True))
    ready = {url: n for url, n in answers.items() if n is not None}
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


# What a server thread reports: a vector, an error on one posting, its server
# going down while holding a posting, or the thread ending.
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
    servers: dict[str, int],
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
    still stored. `batch_number` and `written_before` (this run's earlier
    batches) label progress."""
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
                        vector = embed_document(_session(), server, posting.text).vector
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
                        results.put(("stored", server, posting, vector))
        finally:
            results.put(("stopped", server, None, None))

    threads = sum(servers.values())
    for server, n in servers.items():
        for _ in range(n):
            threading.Thread(target=serve, args=(server,), daemon=True).start()
    live = set(servers)
    downed: list[str] = []
    written, pending, seen = 0, [], 0
    embedded: set[str] = set()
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
            outcome, server, posting, vector = results.get()
            if outcome == "stopped":
                threads -= 1
                continue
            assert posting is not None
            seen += 1
            posting.tried.add(server)
            if outcome == "stored":
                pending.append(storage.vector_row(posting, vector))
                embedded.add(posting.url)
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
                written += storage.store(pending)
                pending = []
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
            written += storage.store(pending)
    set_aside = [p for p in postings if p.url not in embedded and p.url not in failed]
    return BatchOutcome(written=written, failed=failed, set_aside=set_aside, downed=downed)
