"""Embeds every posting with the model the fleet serves itself.

Two kinds of posting are selected, in this order. First, the ones some person
can see now (api.board.visibility.across_users) whose current page has no
vector, or a vector from an older page, or from before its company's text
profile last changed: what the similarity panel reads stays current. Then
every other posting with page text that has never been embedded, newest
first, so the whole corpus is there for analysis. A posting outside the
visible slice is embedded once: a later page or profile does not re-select
it, and its row's content_row_id and profiled_at say what it was embedded
from. Selection and text preparation are in `batches`.

A run takes them `local_embed_batch` at a time, resuming the walk of the
corpus where the last run left it (_walk_start), and embeds each batch on
every server this host names that answers (`servers`,
core.derivations.local_embeddings), as many at once on each as the server has
slots. So a backfill is one run, or a few if deploys interrupt it, picking up
servers that come and go between batches.

What is embedded is the posting without the paragraphs its company repeats
across roles, and with the company's name masked
(core.derivations.company_text). Each company's shared paragraphs are a
derived profile (`profiles`); a row records the profile it was embedded
under, so a rebuilt profile re-selects its company's visible postings. The
stored hash is of the text embedded, so a re-scrape or a rebuilt profile that
leaves that text unchanged is re-stamped, not embedded again.
"""

from __future__ import annotations

import asyncio
import logging
import threading
from concurrent.futures import Future, ThreadPoolExecutor
from typing import Any, TypedDict

from api import db
from core.derivations.local_embeddings import EmbeddingUnavailable, server_urls
from core.derivations.text_process import TextProcess
from tasks.derivations.local_embeddings import batches, servers, storage
from tasks.derivations.local_embeddings.batches import PostingToEmbed, PreparedBatch
from tasks.runtime import cancelled, checkpoint, set_progress

logger = logging.getLogger(__name__)

KIND = "embed_postings_local"

# A cursor above every job id, so a run's walk starts at the newest job.
_NO_CURSOR = 2**63 - 1


class RunCounts(TypedDict):
    """A run's totals, written to its progress. `servers` names every server
    that answered in the run, `unreachable` every one that missed a batch or
    stopped answering."""

    batches: int
    written: int
    failed: int
    restamped: int
    profiled: int
    servers: list[str]
    unreachable: list[str]


def _embed_prepared(
    task_id: int,
    answering: dict[str, int],
    prepared: PreparedBatch,
    carried: list[PostingToEmbed],
    skip: dict[str, int | None],
    counts: RunCounts,
) -> tuple[bool, list[PostingToEmbed]]:
    """Embeds a prepared batch, with the postings the last batch set aside,
    adding to `counts` and to `skip` (the run's failures, with their job
    ids); returns whether the batch stored or re-stamped anything, and the
    postings it set aside."""
    restamped = storage.restamp(prepared.unchanged) if prepared.unchanged else 0
    postings = [*carried, *prepared.postings]
    outcome = servers.embed_batch(
        task_id, answering, postings, counts["batches"] + 1, counts["written"]
    )
    counts["unreachable"] = sorted(set(counts["unreachable"]) | set(outcome.downed))
    failed = [(p.url, p.job_id) for p in postings if p.url in outcome.failed] + [
        (row["url"], row.get("job_id")) for row in prepared.unread
    ]
    skip.update(failed)
    counts["written"] += outcome.written
    counts["failed"] += len(failed)
    counts["restamped"] += restamped
    counts["profiled"] += prepared.profiled
    return bool(outcome.written or restamped), outcome.set_aside


def _walk_start() -> int:
    """Where the walk resumes: the cursor the latest run left in its payload
    (a requeued run's own), or the top if none did or that run's walk was
    exhausted. So failures are retried once a pass, not at the head of every
    run, and a run killed by a deploy loses nothing."""
    row = db.query_one(
        "SELECT payload->'below' AS below FROM tasks "
        "WHERE kind = %s AND payload ? 'below' ORDER BY id DESC LIMIT 1",
        (KIND,),
    )
    below = row and row["below"]
    return below if isinstance(below, int) else _NO_CURSOR


def run(task_id: int) -> RunCounts:
    """Batches of `local_embed_batch` until the walk of the corpus is
    exhausted, a batch stores and re-stamps nothing (every server is
    failing, or what is left cannot be placed on one), no server answers,
    the sweep is switched off, or the run is cancelled.

    The next batch is prepared (selected, its companies profiled, its text
    stripped) while the servers embed the current one, so they wait only for
    the first. Settings are read before each batch is prepared, since a
    backfill run lasts days, so a new batch size applies from the batch
    after the one already prepared. The walk's cursor is checkpointed after
    each batch, never past a posting set aside, and a batch that stores
    nothing leaves it where it was. The servers are asked again before each
    batch, so one that comes back, or goes away, counts from the next batch
    on."""
    urls = server_urls()
    if not urls:
        raise EmbeddingUnavailable("no embedding server configured on this host")
    counts: RunCounts = {
        "batches": 0,
        "written": 0,
        "failed": 0,
        "restamped": 0,
        "profiled": 0,
        "servers": [],
        "unreachable": [],
    }
    below = _walk_start()
    skip: dict[str, int | None] = {}
    carried: list[PostingToEmbed] = []
    current: PreparedBatch | None = None
    stop = threading.Event()
    # Stripping text and building profiles are pure Python over text, and in
    # the worker's interpreter they held the lock the request threads need:
    # profiled on hetzner (2026-11-26), preparing took 44% of the worker's
    # samples, request threads waited on it, and four GPUs ran under a third
    # busy. A child process does that work (core.derivations.text_process);
    # pickling the text to it and back, reading pages and hashing stay here.
    with TextProcess() as helper, ThreadPoolExecutor(1) as preparing:
        try:
            while not cancelled(task_id) and db.get_config("local_embedding_enabled"):
                answering, unreachable = servers.answering(urls)
                counts["servers"] = sorted(set(counts["servers"]) | set(answering))
                counts["unreachable"] = sorted(set(counts["unreachable"]) | set(unreachable))
                if not answering:
                    if not counts["batches"]:
                        raise EmbeddingUnavailable(
                            f"no embedding server answers: {', '.join(unreachable)}"
                        )
                    break
                cap = int(db.get_config("local_embed_batch"))
                if current is None:
                    current = batches.prepare(
                        cap, below, skip, frozenset(), stop, task_id=task_id, helper=helper
                    )
                    assert current is not None
                upcoming: Future[PreparedBatch | None] | None = None
                if not current.exhausted:
                    in_flight = current.visible | {p.url for p in carried if p.job_id is None}
                    upcoming = preparing.submit(
                        batches.prepare,
                        cap,
                        current.walked_to,
                        dict(skip),
                        frozenset(in_flight),
                        stop,
                        helper=helper,
                    )
                progressed, carried = _embed_prepared(
                    task_id, answering, current, carried, skip, counts
                )
                counts["batches"] += 1
                if progressed:
                    # Not past a set-aside posting, should the run end before
                    # the next batch takes it.
                    aside = [p.job_id for p in carried if p.job_id is not None]
                    below = max(aside) + 1 if aside else current.walked_to
                # An exhausted walk starts again from the top, unless postings
                # are left over, or every posting the batch had failed (the
                # servers, more likely than the pages): those are retried first.
                restart = current.exhausted and not carried and (progressed or not current.postings)
                ours = checkpoint(
                    task_id,
                    counts["written"],
                    counts["written"] + counts["failed"],
                    f"batch {counts['batches']}: embedded {counts['written']} this run",
                    dict(counts),
                    payload={"below": None if restart else below},
                )
                if not ours or upcoming is None or not progressed:
                    break
                current = upcoming.result()
                if current is None:
                    break
        finally:
            stop.set()
    return counts


async def handle_embed_postings_local(task_id: int, payload: dict[str, Any]) -> None:
    if not db.get_config("local_embedding_enabled"):
        set_progress(task_id, 0, 0, "switched off")
        return
    counts = await asyncio.to_thread(run, task_id)
    set_progress(
        task_id,
        counts["written"],
        counts["written"] + counts["failed"],
        f"embedded {counts['written']}, {counts['failed']} failed, "
        f"{counts['restamped']} unchanged"
        + (f"; not answering: {', '.join(counts['unreachable'])}" if counts["unreachable"] else ""),
        extra=dict(counts),
    )
    logger.info("%s: %s", KIND, counts)
