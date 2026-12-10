"""Source ingest: pull a board, record what it lists, and cache the pages
of the postings it admits.

The worker enqueues an ingest_source task for each active source whose own
pull interval is due, once per ingest cycle. Its steps, in order: take this
address's slot for the board's host, pull the listings (`_pull`, which
defers the task when the failure is this address's rather than the
board's), replace redirector links with their targets, record the listings,
the admitted postings and what the pull observed of availability
(`_record_pull`), store the admitted postings' page text (`_cache_pages`),
and enqueue the cycle's filter runs (`schedule_filter_runs`).
"""

from __future__ import annotations

import asyncio
import logging
import re
import socket
import time
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any

from api import (
    ai_pause,
    budget,
    db,
    filter_runs,
    hosts,
    metrics,
    pull_budget,
    pull_cadence,
    queue,
    telemetry,
    time_zone,
)
from api.ai import verdicts
from api.config_keys.catalog import LISTINGS_SEEN_REFRESH_HOURS, SOURCE_TITLE_PATTERNS_ENABLED
from api.config_keys.fetching import (
    INGEST_GIVE_UP_AFTER_FAILURES,
    INGEST_HOST_PACE_SECONDS,
    INGEST_OTHER_ADDRESS_DAYS,
)
from api.fleet import WORKER_FRESH
from core import env, page_fetches
from core.fetching.boards import formats
from core.fetching.boards.common import PartialPull
from core.fetching.hosts import pace_key
from core.payloads.objects import encode_payload
from tasks.board import content_ready_urls
from tasks.runtime import Deferred, cancelled, checkpoint, set_progress

if TYPE_CHECKING:
    from core.fetching.posting import JobPosting

logger = logging.getLogger(__name__)


def _worker_could_not_resolve(source: str, exc: BaseException) -> bool:
    """The pull failed because this worker could not look the host up, and the
    board pulled fine within the last two days. That is the worker's network:
    one worker's resolver dropped out in bursts on 2026-11-21 and 22 (12 boards in
    one minute), and each burst counted a failure against every board caught
    in it toward switching them off. A board with no recent success may have a
    domain that is really gone, so it fails as before."""
    seen: set[int] = set()
    cause: BaseException | None = exc
    while cause is not None and id(cause) not in seen:
        seen.add(id(cause))
        if isinstance(cause, socket.gaierror) or isinstance(
            getattr(cause, "reason", None), socket.gaierror
        ):
            break
        cause = cause.__cause__ or cause.__context__
    else:
        return False
    return bool(
        db.query_one(
            "SELECT 1 FROM tasks WHERE kind = 'ingest_source' AND payload->>'source' = %s "
            "AND status = 'done' AND finished_at > now() - interval '2 days' LIMIT 1",
            (source,),
        )
    )


def _switch_off_if_given_up(source: str, exc: Exception) -> None:
    """This failed pull, with the run before it, reached
    ingest_give_up_after_failures: the board is switched off, which makes
    its postings unavailable (catalog.AVAILABLE) and puts it on the
    sources_switched_off warning so an administrator sees why. Switched back on, the board is pulled at
    the next cycle and one more failure switches it off again."""
    run = queue.failure_runs([source]).get(source)
    failures = (run["failures"] if run else 0) + 1  # this pull is still running
    if failures < INGEST_GIVE_UP_AFTER_FAILURES.read():
        return
    if not db.execute_count(
        "UPDATE sources SET active = false WHERE name = %s AND active", (source,)
    ):
        return
    logger.warning(f"Ingest {source}: switched off after {failures} failed pulls in a row")
    telemetry.capture(
        "source_switched_off",
        properties={"source": source, "failures": failures, "error": str(exc)[:500]},
    )


async def handle_ingest_source(task_id: int, payload: dict[str, Any]) -> None:
    """Pull one board and record what it lists, then cache the admitted
    postings' pages and schedule the cycle's filter runs.

    Ingest caches pages but runs NO AI. It reached here through the task
    queue, which makes it scheduled work, and the rule for scheduled work is
    that it batches: the hourly verify_new task settles closed+clearance as
    one half-price call per job.
    """
    from core.fetching import client
    from core.fetching.posting import FALLBACK_CUTOFF_TS

    source = db.query_one("SELECT * FROM sources WHERE name = %s AND active", (payload["source"],))
    if not source:
        raise LookupError(queue.INACTIVE_SOURCE_ERROR)

    client.set_pace(INGEST_HOST_PACE_SECONDS.read())
    host = pace_key(source["listings_url"])
    # This address's slot for the host, or the task waits for it: the claim
    # checks the same row, so this is the race of two workers on one address.
    # The slot is charged for the requests the pull is expected to make (the
    # scheduler's estimate, or the source's own for a pull someone asked
    # for), and settled against what it made once it ends (api.hosts).
    expected = payload.get("requests") or pull_budget.estimate(
        source["listings_url"], source.get("pull_requests")
    )
    opens = hosts.take(host, requests=expected)
    if opens is not None:
        raise Deferred(opens)
    try:
        listed, complete, requests = await _pull(task_id, source, host)
    except PullStopped:
        logger.info(f"Ingest {source['name']}: stopped mid-pull, the task is no longer ours")
        return
    hosts.settle(host, expected, requests)
    hosts.succeeded(host)
    listed, moved = await asyncio.to_thread(_resolve_redirects, listed)
    pull = _record_pull(task_id, source, listed, moved, complete)
    # The source's next interval and request estimate (api.pull_cadence): a
    # posting that appeared, came back or left is a change.
    interval = pull_cadence.record_pull(
        source["name"], changed=bool(pull.observed), complete=complete, requests=requests
    )

    # Caching the page stays here on purpose. verify_new can only batch a job
    # whose text is already stored, and leaving that to fetch_missing_content
    # (100/cycle) would throttle verification far below the ingest rate.
    # refresh_content also tags where the text came from, which is what keeps
    # the ats_text_collapse detector fed with live-ingest data.
    candidates = [
        p for p in pull.admitted if p.active and p.url and p.date_posted >= FALLBACK_CUTOFF_TS
    ]
    cache_counts = await _cache_pages(task_id, source["name"], candidates)
    if cache_counts is None:
        return
    # The counts the health detectors read: a feed that returned nothing, a
    # pattern that admits nothing, a worker whose fetches stopped landing.
    # Kept on the task because nothing else records what one ingest saw.
    set_progress(
        task_id,
        len(candidates),
        len(candidates),
        source["name"],
        extra={
            "fetched": pull.fetched,
            "kept": len(pull.pattern_matched),
            "admitted": len(pull.admitted),
            "pattern_enforced": pull.pattern_enforced,
            **cache_counts,
            "retired": pull.retired,
            "complete": complete,
            "observed": pull.observed,
            "listings_inline": pull.listings_inline,
            "pull_requests": requests,
            "pull_interval_hours": interval,
        },
    )

    schedule_filter_runs(payload.get("cycle", "manual"))


@dataclass(frozen=True)
class _RecordedPull:
    """What one pull put on record, and the postings it admitted to the catalog."""

    fetched: int
    pattern_matched: list[JobPosting]
    admitted: list[JobPosting]
    pattern_enforced: bool
    observed: dict[str, int]
    listings_inline: int

    @property
    def retired(self) -> int:
        """Postings this pull recorded as no longer listed."""
        return self.observed.get("unlisted", 0)


def _record_pull(
    task_id: int,
    source: dict[str, Any],
    listed: list[JobPosting],
    moved: list[JobPosting],
    complete: bool,
) -> _RecordedPull:
    """Store what the board listed: every listing as evidence, the postings
    its title pattern admits in the catalog, and what the pull observed of
    each posting's availability."""
    from core import catalog

    fetched = len(listed)
    pattern_enforced = SOURCE_TITLE_PATTERNS_ENABLED.read()
    if source["title_pattern"]:
        keep = re.compile(source["title_pattern"], re.IGNORECASE)
        pattern_matched = [p for p in listed if keep.search(p.title)]
    else:
        pattern_matched = listed
    admitted = pattern_matched if pattern_enforced else listed
    # Everything the board returned stays on record, admitted or not, with
    # the text the listing carried: a candidate pattern is judged against the
    # titles the board actually listed, a posting a better pattern admits
    # arrives here on the next pull, and a backfill reads the text from here
    # instead of scraping the page again.
    listings_inline = catalog.record_listings(
        listed,
        source["name"],
        source["title_pattern"] or "",
        {p.url for p in pattern_matched},
        LISTINGS_SEEN_REFRESH_HOURS.read(),
    )
    if listings_inline:
        # Object storage was unavailable, so this pull's new text and raw
        # records went inline. Nothing is lost and the next pull moves them,
        # but an outage that lasts is a table growing back, so it is said.
        telemetry.capture(
            "listings_stored_inline",
            properties={"source": source["name"], "values": listings_inline},
        )
    upserted = catalog.upsert_postings(admitted, source["name"])
    # What the pull says, as facts: availability is read from them
    # (catalog.AVAILABLE, stored in jobs.available). A complete pull of a
    # board that lists every open posting (formats.AUTHORITATIVE) records the
    # rows it left out as unlisted, which makes them unavailable; an
    # aggregator's absence never closes anything; and a pull that cannot show
    # it saw everything (partial, or empty, which is a broken fetch rather
    # than an empty board) records no absence. jobs.active is frozen and not
    # written (docs/agents/architecture-migration.md, the jobs.active
    # contract).
    authoritative = formats.format_for_url(source["listings_url"]).authoritative
    observed = catalog.observe(
        source["name"],
        task_id,
        listed + moved,
        {p.url for p in pattern_matched},
        None if not (fetched and complete) else "unlisted" if authoritative else "not_listed",
    )
    pull = _RecordedPull(
        fetched, pattern_matched, admitted, pattern_enforced, observed, listings_inline
    )
    metrics.INGEST_JOBS.labels(source["name"], "retired").inc(pull.retired)
    metrics.INGEST_JOBS.labels(source["name"], "fetched").inc(fetched)
    metrics.INGEST_JOBS.labels(source["name"], "title_pattern_missed").inc(
        fetched - len(pattern_matched)
    )
    metrics.INGEST_JOBS.labels(source["name"], "title_excluded").inc(fetched - len(admitted))
    metrics.INGEST_JOBS.labels(source["name"], "upserted").inc(upserted)
    logger.info(
        f"Ingest {source['name']}: fetched {fetched}, "
        f"pattern missed {fetched - len(pattern_matched)}, "
        f"admitted {len(admitted)}, upserted {upserted}"
    )
    return pull


def _resolve_redirects(listed: list[JobPosting]) -> tuple[list[JobPosting], list[JobPosting]]:
    """The pull with each redirector link (core.fetching.redirects) replaced
    by the posting it points to, its raw_url keeping the link; and, for each
    replaced, the link as an inactive posting, so a catalog row stored under
    the link before is observed unlisted: the source lists that posting at
    its own URL now. A link that could not be resolved stays as listed and
    is asked again next pull. Two links to one posting, or a link to a
    posting the pull also lists, are one posting."""
    from core.fetching import redirects

    targets = redirects.resolve(p.url for p in listed if p.url)
    if not targets:
        return listed, []
    out: list[JobPosting] = []
    seen: set[str] = set()
    moved = []
    for listed_posting in listed:
        posting = listed_posting
        target = targets.get(posting.url)
        if target and target != posting.url:
            moved.append(replace(posting, active=False))
            posting = replace(posting, url=target)
        if posting.url and posting.url in seen:
            continue
        seen.add(posting.url)
        out.append(posting)
    return out, moved


# How often a pull reports the requests it has made. The stall detector waits
# task_progress_stall_minutes (30) for progress to move, and one write a
# minute keeps a pull of thousands of requests from writing per request.
PULL_PROGRESS_SECONDS = 60.0


class PullStopped(Exception):
    """The task is no longer this worker's to run (cancelled, or claimed
    elsewhere): the pull stops without counting as a failed pull."""


class _PullProgress:
    """Reports, at most once a minute, how many distinct requests a pull has
    made, as the task's progress.

    A sliced tenant's pull makes thousands of requests over an hour or more;
    before this, progress moved only after the pull, and
    `task_progress_stalled` fired on pulls that were working (8 to 19 a night
    from 2026-11-20). Distinct, not every request: a pager re-asking the same
    page adds nothing, so a looping pull still reads as stalled. The total is
    unknown until the pull ends, so it is 0 and the queue shows no bar.

    The write is best effort: a database error is logged, never raised into
    the pull, which would record a board that answered as a failed pull. A
    write the task refuses (cancelled, or no longer ours) stops the pull.
    """

    def __init__(self, task_id: int, source: str) -> None:
        self.task_id, self.source = task_id, source
        self.seen: set[int] = set()
        self.reported_at = time.monotonic()

    @property
    def requests(self) -> int:
        return len(self.seen)

    def __call__(self, request: str) -> None:
        self.seen.add(hash(request))
        now = time.monotonic()
        if now - self.reported_at < PULL_PROGRESS_SECONDS:
            return
        self.reported_at = now
        try:
            ours = checkpoint(
                self.task_id,
                self.requests,
                0,
                f"{self.source}: reading the board, {self.requests} requests so far",
                extra={"pull_requests": self.requests},
            )
        except Exception:
            logger.exception(f"Ingest {self.source}: could not record pull progress")
            return
        if not ours:
            raise PullStopped(self.source)


def refused_here(task_id: int, source: str) -> bool:
    """A 403 that only this address gets: another address pulled this board
    within `ingest_other_address_days`, has a live worker that claims
    ingest, and has not refused this task. Then this address goes on the
    task's `refused_by`, which the claim skips, and the pull is deferred for
    that address, spending no attempt and no failure. With no such address
    the 403 is the board's and fails as before, so a board that refuses
    everyone is still switched off, and a pull is never left waiting for an
    address with no live worker to take it.

    oracle_inova answered one address 403 on every pull from 2026-10-29 while
    two others were never refused (host_budget ok 10 and 18, refused 0),
    and it reached 7 of the 8 failures that switch a board off (2026-11-25).
    The refusal is the address's for this board alone, so it widens no host
    gap: one host key covers every Workday tenant.
    """
    row = db.query_one(
        """
        SELECT COALESCE(t.payload->'refused_by', '[]'::jsonb) AS refused_by,
               EXISTS (
                 SELECT 1 FROM tasks d
                 JOIN worker_status w ON w.name = d.worker
                 WHERE d.kind = 'ingest_source' AND d.status = 'done'
                   AND d.payload->>'source' = %(source)s
                   AND d.finished_at > now() - make_interval(days => %(days)s)
                   AND COALESCE(w.egress_group, w.name) <> %(egress)s
                   AND NOT (COALESCE(t.payload->'refused_by', '[]'::jsonb)
                            ? COALESCE(w.egress_group, w.name))
                   -- That address can still take the pull: a worker on it is
                   -- alive and claims ingest.
                   AND EXISTS (
                     SELECT 1 FROM worker_status live
                     WHERE COALESCE(live.egress_group, live.name)
                           = COALESCE(w.egress_group, w.name)
                       AND live.last_seen > now() - %(fresh)s::interval
                       AND (cardinality(live.kinds) = 0 OR 'ingest_source' = ANY(live.kinds))
                       AND NOT ('ingest_source' = ANY(live.excluded_kinds)))
               ) AS served_elsewhere
        FROM tasks t WHERE t.id = %(task)s
        """,
        {
            "source": source,
            "days": INGEST_OTHER_ADDRESS_DAYS.read(),
            "egress": hosts.EGRESS_GROUP,
            "fresh": WORKER_FRESH,
            "task": task_id,
        },
    )
    if not row or not row["served_elsewhere"]:
        return False
    # checkpoint writes only while the task is running and still ours.
    if not checkpoint(
        task_id,
        0,
        0,
        f"{source}: refused (403) on {hosts.EGRESS_GROUP}; going to another address",
        payload={"refused_by": sorted({*row["refused_by"], hosts.EGRESS_GROUP})},
    ):
        raise PullStopped(source)
    logger.warning(f"Ingest {source}: refused (403) on {hosts.EGRESS_GROUP} only; deferred")
    telemetry.capture(
        "ingest_address_refused", properties={"source": source, "egress": hosts.EGRESS_GROUP}
    )
    return True


async def _pull(
    task_id: int, source: dict[str, Any], host: str
) -> tuple[list[JobPosting], bool, int]:
    """The board's postings, whether the pull saw all of them, and the
    distinct requests it made. A refusal defers the task; any other failure
    is recorded and raised."""
    from core.fetching import client

    zone = time_zone.name()
    progress = _PullProgress(task_id, source["name"])

    def read() -> list[JobPosting]:
        with client.on_request(progress):
            return formats.fetch_listings(source["listings_url"], source["company"], time_zone=zone)

    try:
        listed = await asyncio.to_thread(read)
        return listed, True, progress.requests
    except PartialPull as partial:
        return partial.postings, False, progress.requests
    except PullStopped:
        raise
    except Exception as exc:
        response = getattr(exc, "response", None)
        # An AWS WAF challenge is the same refusal in another shape: Eightfold
        # answers 405 with x-amzn-waf-action: captcha once an address has
        # asked too much (on 2026-10-05, every tenant tried but Microsoft), and
        # counted as a failure it would switch the boards off.
        if getattr(response, "status_code", None) == 429 or (
            response is not None and response.headers.get("x-amzn-waf-action")
        ):
            # The host said too many for THIS address: its slot closes for a
            # cooldown (api.hosts.refused), but the pull itself goes back almost at once, so an
            # address the host is not refusing takes it. Holding the pull
            # until the refused address reopened kept work waiting on the one
            # address that could not do it (0 for 18, 2026-09-06).
            hosts.refused(host, retry_after=hosts.retry_after(response))
            raise Deferred(hosts.soon()) from exc
        if getattr(response, "status_code", None) == 403 and refused_here(task_id, source["name"]):
            raise Deferred(hosts.soon()) from exc
        if _worker_could_not_resolve(source["name"], exc):
            logger.warning(f"Ingest {source['name']}: name lookup failed on this worker; deferred")
            raise Deferred(hosts.soon()) from exc
        # The board itself failed to answer: the source, the host and the
        # HTTP status when there was one, so a board going dark is a query
        # rather than a traceback search.
        telemetry.capture(
            "ingest_pull_failed",
            properties={
                "source": source["name"],
                "fetch_host": host,
                "status": getattr(response, "status_code", None),
                "error_class": type(exc).__name__,
                "error": str(exc)[:500],
            },
        )
        _switch_off_if_given_up(source["name"], exc)
        raise


async def _cache_pages(
    task_id: int, source: str, candidates: list[JobPosting]
) -> dict[str, int] | None:
    """Store the page text of every candidate that has none, and count what
    happened. None when the task was cancelled part way."""
    # One query to learn which postings already have text, instead of a
    # round trip per posting. The largest source carries ~2,800 active jobs
    # and almost all of them are already cached, so the per-posting form was
    # ~2,800 sequential queries pulling ~15MB to compute a boolean, hourly.
    have_content = content_ready_urls([p.url for p in candidates])
    # A posting whose fetch keeps coming back empty waits longer each time
    # and is eventually given up on (verdicts.fetch_parked_sql).
    tried_recently = verdicts.fetch_parked_urls(
        [p.url for p in candidates if p.url not in have_content]
    )
    cached = fetch_failed = needs_browser = gone = deferred = 0

    def defer() -> None:
        nonlocal deferred
        deferred += 1

    # The listing call already carried these postings' text, in the same
    # shape the ATS resolver would have fetched it. Storing it is an upload
    # and an insert per page bundle; fetching it again is the request that gets a
    # worker blocked.
    listed: list[page_fetches.Fetch] = []
    listed_bytes = 0

    async def store_listed() -> None:
        nonlocal cached, listed_bytes
        listed_bytes = 0
        if listed:
            await asyncio.to_thread(page_fetches.record_many, list(listed))
            cached += len(listed)
            metrics.INGEST_JOBS.labels(source, "cached").inc(len(listed))
            listed.clear()

    for i, p in enumerate(candidates):
        if i % 10 == 0 and cancelled(task_id):
            await store_listed()
            logger.info(f"Task {task_id} cancelled mid-ingest")
            return None
        if p.url in have_content or p.url in tried_recently:
            continue
        if p.description:
            # Stored a page bundle at a time: the batch is uploaded before the
            # posting that would carry it past one bundle joins it.
            size = len(encode_payload(p.description))
            if listed and listed_bytes + size > page_fetches.PAGE_BUNDLE_MAX_BYTES:
                await store_listed()
            listed.append(page_fetches.Fetch(p.url, "passed", "listing text", p.description))
            listed_bytes += size
            continue
        # Without the browser, the fetch's own row says whether it stopped
        # where the browser would have started; an older row must not.
        before = (
            None if env.BROWSER_FETCH else await asyncio.to_thread(page_fetches.latest_id, p.url)
        )
        held = deferred
        try:
            content, closure = await verdicts.refresh_content(
                p.url, company=p.company, job_title=p.title, context="ingest", on_deferred=defer
            )
        except Exception as exc:
            fetch_failed += 1
            logger.warning(f"Ingest {source}: content fetch failed for {p.url}")
            # Swallowed on purpose so one page cannot fail the pull, which is
            # exactly why it must be recorded somewhere else.
            telemetry.capture_exception(
                exc, properties={"source": source, "url": p.url, "context": "ingest"}
            )
            continue
        if closure:
            gone += 1
            continue
        if deferred > held:
            # The host's slot went to a pull or is held (api.hosts.take_read):
            # nothing was asked, so nothing failed; the backfill reads it.
            continue
        if not content:
            # A page this host would have read with the browser it runs
            # without is not a failed fetch, so a worker's failure rate
            # (worker_fetches_failing) does not read it as a blocked address.
            if before is not None and await asyncio.to_thread(
                page_fetches.needs_browser, p.url, before
            ):
                needs_browser += 1
            else:
                fetch_failed += 1
            continue
        cached += 1
        metrics.INGEST_JOBS.labels(source, "cached").inc()
        if cached % 5 == 0:
            set_progress(task_id, i + 1, len(candidates), source)
    await store_listed()
    return {
        "already_cached": len(have_content),
        "skipped_recent_failure": len(tried_recently),
        "cached": cached,
        "fetch_failed": fetch_failed,
        "needs_browser": needs_browser,
        "gone": gone,
        "deferred": deferred,
    }


def schedule_filter_runs(cycle: str) -> None:
    """One filter run per entitled user per ingest cycle.

    A run that has not split yet (pending or running) blocks the next: two
    splitters would select the same jobs. A run that HAS split and is waiting
    on its chunks does not block, because the splitter excludes every url a
    live chunk holds (board.in_flight_urls) and so judges only what arrived
    since. Before that exclusion the guard covered 'waiting' too, and one
    chunk parked on a straggler batch kept a user's new postings unjudged
    until the provider finished it - 6,226 postings for 14 hours on
    2026-09-04.
    """
    if ai_pause.paused():
        return
    users = db.query(
        f"""
        SELECT DISTINCT u.id FROM users u
        JOIN user_source_set us ON us.user_id = u.id
        JOIN user_filters uf ON uf.user_id = u.id AND uf.enabled
        WHERE {budget.entitled_sql("u")}
        """,
        budget.entitled_params(),
    )
    for u in users:
        filter_runs.enqueue(
            u["id"], None, policy="scheduled", dedupe_key=f"runall:{u['id']}:{cycle}"
        )


async def handle_retire_switched_off(task_id: int, payload: dict[str, Any]) -> None:
    """Brings jobs.available to catalog.AVAILABLE over the whole catalog
    (catalog.reconcile_available). A switched-off source's postings stop
    being available here, within the hour, unless a switched-on source lists
    them; so does a title pattern setting flip. The task keeps its name,
    which the worker's schedule and its history key on."""
    from core import catalog

    reconciled = await asyncio.to_thread(catalog.reconcile_available)
    set_progress(
        task_id,
        reconciled,
        reconciled,
        f"stored availability changed on {reconciled} postings",
        extra={"available_reconciled": reconciled},
    )
