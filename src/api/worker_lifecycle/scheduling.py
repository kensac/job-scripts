"""Leaderless cycle scheduling for sources, boards and derived work.

Every worker calls schedule_ingest_cycle on each housekeeping tick. Nothing
elects a leader: each enqueue carries a dedupe key built from the cycle's time
bucket, so however many workers run the pass, each task is created once per
bucket across the fleet.
"""

from __future__ import annotations

import datetime
import logging
import os

from api import (
    ai_pause,
    db,
    embedding_settings,
    hosts,
    managed_boards,
    queue,
    telemetry,
    user_settings,
)
from api.board import visibility
from api.config_keys.boards import BOARD_REFRESH_MINUTES
from api.config_keys.fleet import INGEST_INTERVAL_MINUTES
from api.config_keys.instance import PAYLOAD_COLLECTION_MODE, PAYLOAD_COMPRESSION_MODE
from api.config_keys.mail import MAIL_CLASSIFICATION_ENABLED
from api.mail import match as mail_match
from api.queue import enqueue
from api.sources import cadence, pull_budget
from api.worker_lifecycle import capabilities
from core.derivations.embeddings import KIND as EMBED
from core.env import WORKER_NAME
from core.fetching.hosts import pace_key
from core.needs import Need
from tasks.registry import DERIVATIONS

logger = logging.getLogger(__name__)


# How often to ask the provider whether parked batches have landed. One
# minute, matching the housekeeping tick, which is the floor: a finer bucket
# cannot fire more often than the loop that reads it.
#
# It shares no bucket with the ingest cycle deliberately. On the hourly one a
# parked task could sit an hour after its batch had finished, and across a
# multi-round backfill that latency exceeds the provider's own turnaround.
#
# Cost is one provider call per OPEN batch and nothing at all when there are
# none, so the frequency is bounded by politeness rather than expense.
BATCH_POLL_MINUTES = int(os.environ.get("JOBTRACKER_BATCH_POLL_MINUTES", "1"))

# The (cycle, board id) pairs this process has already tried to admit, so a
# board refused or failed once is not retried on every tick of the same cycle.
# Pairs from earlier cycles are dropped at the start of each pass.
_managed_board_schedule_attempts: set[tuple[str, int]] = set()

# A task in one of these statuses is waiting to run or running now.
_QUEUED_OR_RUNNING = ("pending", "running")


def _bucket_start(now: datetime.datetime, minutes: int) -> datetime.datetime:
    """The start of the `minutes`-wide bucket `now` falls in. Buckets are
    counted from the Unix epoch, not within the hour, so each is `minutes`
    long whatever the width: board_refresh_minutes takes any positive number,
    and counted within the hour 90 gave a bucket an hour and 45 a bucket of
    15 after each of 45. A divisor of 60 starts on the same minutes either
    way."""
    width = minutes * 60
    return datetime.datetime.fromtimestamp(now.timestamp() // width * width, datetime.UTC)


def _bucket_label(now: datetime.datetime, minutes: int) -> str:
    """A bucket's start as the cycle label dedupe keys carry."""
    return _bucket_start(now, minutes).strftime("%Y-%m-%dT%H:%M")


def _task_in_flight(kind: str, statuses: tuple[str, ...] = _QUEUED_OR_RUNNING) -> bool:
    """Whether any task of `kind` is in one of `statuses`.

    The dedupe key stops a second task in the same bucket; this stops a queue
    of them across buckets, for the kinds where a second run waiting behind
    the first has nothing of its own to do."""
    found = db.query_one(
        "SELECT 1 FROM tasks WHERE kind = %s AND status = ANY(%s) LIMIT 1",
        (kind, list(statuses)),
    )
    return found is not None


def schedule_ingest_cycle() -> None:
    """Enqueue every task due this cycle, once across the fleet.

    The steps run in a fixed order, and a step that raises skips the ones
    after it until the next tick: the worker's housekeeping logs it. While AI
    is paused (api.ai_pause) nothing that pays a model is enqueued; the non-AI
    work around it keeps its schedule."""
    now = datetime.datetime.now(datetime.UTC)
    cycle = _bucket_label(now, INGEST_INTERVAL_MINUTES.read())
    _schedule_source_pulls(now, cycle)
    _schedule_storage_upkeep(cycle)
    _schedule_board_recomputes(now)
    _managed_board_schedule_attempts.intersection_update(
        {key for key in _managed_board_schedule_attempts if key[0] == cycle}
    )
    ai_on = not ai_pause.paused()
    if ai_on:
        _schedule_managed_boards(cycle)
    day = now.strftime("%Y-%m-%d")
    _schedule_applications(cycle, day, ai_on)
    _schedule_embeddings_and_ranking(cycle, day, ai_on)
    _schedule_mail(cycle, ai_on)
    # Every derived fact (pay, requirements, job profiles, locations): one
    # pass each, only when switched on and none is in flight.
    for derivation in DERIVATIONS if ai_on else ():
        derivation.schedule(cycle)
    enqueue("send_digests", {"cycle": day}, dedupe_key=f"digest:{day}")
    enqueue("data_health", {"cycle": cycle}, dedupe_key=f"health:{cycle}")
    # The answer ledger's hourly sums (api.ledger_rollup): the hours writes
    # dirtied and the hour just completed. Reads are exact without it; it
    # decides how much of a month's read is already added up.
    enqueue("ledger_rollup", {"cycle": cycle}, dedupe_key=f"ledger-rollup:{cycle}")
    _schedule_batch_poll(now)
    _schedule_verification(cycle, ai_on)
    # Backlog walker: jobs ingested before content-caching existed (or whose
    # scrape failed) can never be checked until their page is cached.
    enqueue("fetch_missing_content", {"cycle": cycle}, dedupe_key=f"content:{cycle}")


def _schedule_source_pulls(now: datetime.datetime, cycle: str) -> None:
    """One ingest_source task for each active source that is due, within the
    cycle's budget (api.sources.pull_budget).

    One set-based query, then ON CONFLICT inserts; the per-cycle dedupe key
    is what makes this race-safe across the fleet. It must stay one query:
    every worker runs this on EVERY poll, and #483 (2026-09-09) replaced it
    with one locked transaction per active source (FOR UPDATE on the source
    row plus four round trips), 389 of them a poll. Beside the database that
    took a second; on the four workers at 100 to
    200 ms a round trip it took minutes, the loop began the next poll's
    pass as soon as it finished, and four of six workers never reached
    worker_status or a claim again, with healthy containers and clean
    logs. task_admission.enqueue stays for the request-triggered kinds,
    which run once per request, not per poll.

    A source whose last cycle's ingest has not been claimed yet gets no
    second one. Without this a queue that falls behind the hour grows by
    one task per source per hour and never catches up: 69 boards added at
    once on 2026-09-04 were still pending 40 minutes later behind two
    aggregator ingests, with the next cycle due to add 79 more. A RUNNING
    ingest does not block the next cycle's task, because that one will be
    claimed as soon as it finishes.

    A source is skipped while its last successful or in-flight ingest is
    younger than its interval (cadence.INTERVAL_SQL). The last pull of
    every source is read in one pass over the pulls within the ceiling
    (idx_tasks_status, idx_tasks_ingest_finished) and hash-joined: probing
    idx_tasks_ingest_source once per source was about 5,200 probes and 15,500
    buffers a cycle (2026-12-06); one pass reads about 4,700 buffers. Hourly sources
    (interval 1) are governed by the per-cycle dedupe alone, which is exact
    where an age check drifts. An interval of whole days is counted back
    from daily_ingest_hour instead (queue.daily_pull_anchor), so those
    boards are pulled at that hour, not 24 hours after a first pull that
    landed wherever it did.

    A failed pull counts toward the interval too, and a run of them backs
    off (queue.backing_off), so a board answering 404 is not pulled every
    hour: every board together failed 1,509 pulls in the week to 2026-10-04.
    Asked in a second query of only the sources this one selects, because
    over every source it is 0.68 s, every minute, on every worker.

    Of what is due, the cycle takes what fits its budget of the ingest
    workers' slot time and each rated host's room in requests
    (api.hosts.room), overdue sources first (pull_budget.take); the rest
    are due again next cycle. A source's slot time is how long its latest
    finished pull ran, read in the same pass over its pulls. Each pull
    carries its estimates, which is how a later pass in the same cycle
    counts what this one spent."""
    current = cadence.settings()
    due = db.query(
        f"""
        WITH latest AS (
          SELECT t.payload->>'source' AS source, max(t.created_at) AS pulled_at,
                 -- How long its latest finished pull held a slot, the
                 -- budget's estimate of the next (api.sources.pull_budget).
                 (array_agg(EXTRACT(EPOCH FROM t.finished_at - t.started_at)::float8
                            ORDER BY t.finished_at DESC)
                    FILTER (WHERE t.status = 'done' AND t.started_at IS NOT NULL))[1]
                   AS pull_seconds
          FROM tasks t
          WHERE t.kind = 'ingest_source'
            AND (t.status = 'running'
                 OR (t.status = 'done' AND t.finished_at > now() - make_interval(hours => %(widest)s)))
            AND t.created_at > now() - make_interval(hours => %(widest)s)
          GROUP BY 1),
        cadence AS (
          SELECT s.name, s.listings_url, s.pull_requests,
                 {cadence.INTERVAL_SQL} AS hours, {cadence.OVERDUE_SQL} AS cap
          FROM sources s WHERE s.active)
        SELECT c.name, c.listings_url, c.pull_requests, l.pull_seconds,
               l.pulled_at IS NULL
                 OR l.pulled_at <= now() - make_interval(hours => c.cap) AS overdue
        FROM cadence c LEFT JOIN latest l ON l.source = c.name
        WHERE NOT EXISTS (
            SELECT 1 FROM tasks t WHERE t.kind = 'ingest_source' AND t.status = 'pending'
              AND t.payload->>'source' = c.name)
          AND (c.hours <= 1 OR l.pulled_at IS NULL
               OR l.pulled_at <= CASE WHEN c.hours %% 24 = 0
                 THEN %(anchor)s - make_interval(hours => c.hours - 24)
                 ELSE now() - make_interval(hours => c.hours) END)
        """,
        {
            "anchor": queue.daily_pull_anchor(now),
            # No interval and no cap reaches past the ceiling, so no pull
            # older than it decides anything here.
            "widest": current.ceiling,
            **cadence.params(current),
        },
    )
    backing_off = queue.backing_off([source["name"] for source in due])
    due = [source for source in due if source["name"] not in backing_off]
    if not due:
        return
    minutes = INGEST_INTERVAL_MINUTES.read()
    remaining = pull_budget.cycle_budget(minutes) - pull_budget.spent(
        cycle, _bucket_start(now, minutes)
    )
    room = hosts.room(minutes)
    for source, cost in pull_budget.take(due, remaining, seed=cycle, room=room):
        enqueue(
            "ingest_source",
            {
                "source": source["name"],
                "cycle": cycle,
                "host": pace_key(source["listings_url"]),
                "requests": cost.requests,
                "seconds": round(cost.seconds, 1),
            },
            dedupe_key=f"ingest:{source['name']}:{cycle}",
        )


def _schedule_storage_upkeep(cycle: str) -> None:
    """The cycle's catalog and storage housekeeping, none of it paying a model.

    Most of these run one at a time: each is skipped while a task of its kind
    is queued or running, for the reason given beside it."""
    # The other half of the source query: a source it no longer selects is
    # never pulled, so no observation says its postings changed. The hourly
    # reconcile stores what catalog.AVAILABLE says of them, and writes
    # nothing once the catalog agrees (catalog.reconcile_available).
    enqueue("retire_switched_off", {"cycle": cycle}, dedupe_key=f"retire-off:{cycle}")
    # Fetches whose text is not their posting's, judged as texts become shared
    # (tasks.page_text_judging). The walk has one cursor.
    if not _task_in_flight("judge_page_texts"):
        enqueue("judge_page_texts", {"cycle": cycle}, dedupe_key=f"judge-page-texts:{cycle}")
    # Messages whose current event or match pointer lags its log
    # (tasks.mail.pointers). Counting them is a pass over every message,
    # 0.9 s on production on 2026-10-10, so the task counts once a cycle
    # rather than every worker on every poll; a run with none to fill only
    # reads.
    if not _task_in_flight("backfill_mail_pointers"):
        enqueue("backfill_mail_pointers", {"cycle": cycle}, dedupe_key=f"mail-pointers:{cycle}")
    # Payload objects no row references (tasks.payload_collection), once a
    # day: a run lists the whole store, about 3 minutes for 582,000 objects
    # on production (2026-12-09), and a mark waits a day before its delete.
    if PAYLOAD_COLLECTION_MODE.read() != "off" and not _task_in_flight("collect_payloads"):
        day = cycle[:10]
        enqueue("collect_payloads", {"cycle": day}, dedupe_key=f"collect-payloads:{day}")
    # Payload objects still stored as plain JSON, compressed in place
    # (tasks.payload_compression), a bounded run a cycle while the mode is
    # migrate. Once a run finds none left, the next waits a day: a run with
    # nothing to do still lists the store and reads every reference.
    if (
        PAYLOAD_COMPRESSION_MODE.read() == "migrate"
        and not _task_in_flight("compress_payloads")
        and db.query_one(
            "SELECT 1 FROM tasks WHERE kind = 'compress_payloads' AND status = 'done' "
            "AND finished_at > now() - interval '1 day' "
            "AND (progress->>'finished')::boolean LIMIT 1"
        )
        is None
    ):
        enqueue("compress_payloads", {"cycle": cycle}, dedupe_key=f"compress-payloads:{cycle}")
    # Account deletions that a crash, an older worker or an unreachable
    # store or provider left unfinished, taken up again each cycle
    # (tasks.account_deletion). The partial index makes the check a probe of
    # an index that is empty while nothing is waiting.
    if not _task_in_flight("delete_account"):
        for row in db.query(
            "SELECT DISTINCT user_id FROM account_deletions WHERE finished_at IS NULL"
        ):
            enqueue(
                "delete_account",
                {"user_id": row["user_id"]},
                dedupe_key=f"delete-account:{row['user_id']}:{cycle}",
            )


def _schedule_board_recomputes(now: datetime.datetime) -> None:
    """Board membership for every person who can have one, every
    board_refresh_minutes, so new verdicts reach a board without anyone
    touching a preference. Bucketed like the ingest cycle; a person's own
    preference write asks sooner. A users row with no subscription, no
    board row and no upload admits nothing under the predicate, and one
    such row (a probe that signed in once) drew 825 full recomputes in a
    day, 60 percent of the real person's, each producing zero rows.

    A person with a recompute already pending gets no second one: the
    pending one reads everything as of when it runs, so a second has nothing
    of its own to do. Without this a queue that falls behind grows by one
    per person per bucket; on 2026-10-10 66 were stacked for three people.
    A running one does not block, because it may have read what changed."""
    refresh_cycle = _bucket_label(now, BOARD_REFRESH_MINUTES.read())
    for user in db.query(
        f"""
        SELECT id FROM users u
        WHERE (EXISTS (SELECT 1 FROM user_source_set s WHERE s.user_id = u.id)
               OR EXISTS (SELECT 1 FROM user_jobs j WHERE j.user_id = u.id)
               OR EXISTS (SELECT 1 FROM posting_uploads p WHERE p.uploaded_by = u.id))
          AND NOT {visibility.RECOMPUTE_PENDING}
        ORDER BY id
        """
    ):
        enqueue(
            "recompute_board",
            {"user_id": user["id"], "cycle": refresh_cycle},
            dedupe_key=f"board:{user['id']}:{refresh_cycle}",
        )


def _schedule_managed_boards(cycle: str) -> None:
    """Admit a run for each published managed board, tried once per board per
    cycle in this process. A refusal is logged and counted; a failure is
    recorded and does not stop the boards after it."""
    # Admission reads the sponsor's model config, which decrypts their own
    # key and checks the owner's: left to a scheduler that holds both, so a
    # worker without them does not refuse every board each cycle.
    if capabilities.left_to_others(frozenset({Need.MODEL, Need.CREDENTIALS}), WORKER_NAME):
        return
    boards = db.query("SELECT id FROM managed_boards WHERE published ORDER BY id")
    for board in boards:
        attempt = (cycle, board["id"])
        if attempt in _managed_board_schedule_attempts:
            continue
        try:
            managed_boards.admit(board["id"], dedupe_key=f"managed-board:{board['id']}:{cycle}")
        except managed_boards.RunRefusal as exc:
            logger.info(
                "Managed board %s not scheduled: %s (%s)",
                board["id"],
                exc.message,
                exc.code,
            )
            telemetry.capture(
                "managed_board_schedule_refused",
                properties={"managed_board_id": board["id"], "code": exc.code},
            )
        except Exception as exc:
            # One board's failure must not starve the boards after it, nor
            # the rest of the cycle. Recorded because it is swallowed.
            logger.exception("Managed board %s admission failed", board["id"])
            telemetry.capture_exception(exc, properties={"managed_board_id": board["id"]})
        _managed_board_schedule_attempts.add(attempt)


def _schedule_applications(cycle: str, day: str, ai_on: bool) -> None:
    """Application answers, re-verification and the latest-answer
    projection."""
    # Application answers ahead of need, hourly, for each person who has put
    # a resume in: the forms of the postings on their board are read and
    # every question without a draft rides one half-price batch, so the
    # answer is there when the posting is opened. See tasks.application.
    resumes = db.query("SELECT DISTINCT user_id AS id FROM user_resumes ORDER BY 1")
    for user in resumes if ai_on else ():
        enqueue(
            "application_sweep",
            {"user_id": user["id"], "cycle": cycle},
            dedupe_key=f"appsweep:{user['id']}:{cycle}",
        )
    if ai_on:
        enqueue("reverify_open", {"cycle": day}, dedupe_key=f"reverify:{day}")
    # The latest-answer projection (tasks.latest_posting_checks): the urls
    # changed this cycle, and once a day every job.
    enqueue("fold_latest_posting_checks", {"cycle": cycle}, dedupe_key=f"lpc:{cycle}")
    enqueue(
        "fold_latest_posting_checks",
        {"cycle": day, "everything": True},
        dedupe_key=f"lpc-all:{day}",
    )


def _schedule_embeddings_and_ranking(cycle: str, day: str, ai_on: bool) -> None:
    """Postings embedded, the tech scope, and each person's For you ranking.
    None of it while there are no embeddings to read (no endpoint model, or
    one never embedded with that no worker can embed with:
    api.embedding_settings.unavailable), and no kind no live worker claims,
    so nothing waits on a worker that will never come."""
    if embedding_settings.unavailable() is not None:
        return
    claimed = embedding_settings.claimable(
        [EMBED, "train_tech_scope", "score_tech_scope", "train_taste", "rank_for_you"]
    )
    # Postings embedded with the instance's model (tasks.derivations.
    # posting_embeddings). Through an endpoint, which may charge, not while
    # AI is paused; through the fleet's own llama-servers (no endpoint url)
    # it costs nothing, so the pause leaves it running. Two runs would
    # select the same postings.
    paid = bool(embedding_settings.endpoint().base)
    if (ai_on or not paid) and EMBED in claimed and not _task_in_flight(EMBED):
        enqueue(EMBED, {"cycle": cycle}, dedupe_key=f"embed-postings:{cycle}")
    # The tech scope (tasks.tech_scope): its model refitted once a day on the
    # day's recent postings, and the postings new or changed since scoped
    # every cycle. A cycle's scoring before the day's first fit uses the
    # previous model, and none is scored before a model exists. Only while
    # someone's For you ranks it (user_settings.for_you_user_ids).
    for_you_users = user_settings.for_you_user_ids()
    if for_you_users and "train_tech_scope" in claimed:
        enqueue("train_tech_scope", {"cycle": day}, dedupe_key=f"train-tech-scope:{day}")
    if for_you_users and "score_tech_scope" in claimed:
        enqueue("score_tech_scope", {"cycle": cycle}, dedupe_key=f"score-tech-scope:{cycle}")
    # Each taste model refitted once a day (tasks.taste): everyone who has
    # one asked for it by opening the For you page, while their For you
    # ranks a scope. And each person's For you ranking (tasks.for_you)
    # recomputed every cycle, taking in what was scoped or judged since.
    for row in db.query(
        "SELECT DISTINCT user_id FROM ranking_models WHERE kind = 'taste' AND user_id = ANY(%s)",
        (for_you_users,),
    ):
        if "train_taste" in claimed:
            enqueue(
                "train_taste",
                {"cycle": day, "user_id": row["user_id"]},
                dedupe_key=f"train-taste:{row['user_id']}:{day}",
            )
        if "rank_for_you" in claimed:
            enqueue(
                "rank_for_you",
                {"cycle": cycle, "user_id": row["user_id"]},
                dedupe_key=f"rank-for-you:{row['user_id']}:{cycle}",
            )


def _schedule_mail(cycle: str, ai_on: bool) -> None:
    """Sync the inbox, classify and match what it brought in, and probe the
    mail credentials."""
    enqueue("sync_gmail", {"cycle": cycle}, dedupe_key=f"gmail:{cycle}")
    # IMAP needs no probe of its own: its sync logs in every cycle, so a
    # refused password is found by the sync that would have stalled on it.
    enqueue("sync_imap", {"cycle": cycle}, dedupe_key=f"imap:{cycle}")
    # Importing mail nobody classifies is an inbox, not an ingest. The sync
    # above runs hourly, so without these two the pipeline would fill
    # email_messages forever and derive nothing from it.
    #
    # Both carry the same cross-cycle guard as the batched extractions: each
    # parks on the Batch API and can outlive its own cycle, so the dedupe key
    # alone would stack a pass an hour on top of one still waiting. Separate
    # checks so a slow classification does not stop matching from running:
    # matching is cheap and re-runs improve on themselves as new board rows
    # appear, which is exactly when it should not be blocked.
    if (
        ai_on
        and MAIL_CLASSIFICATION_ENABLED.read()
        and not _task_in_flight(
            "classify_mail", ("pending", "running", "waiting", "awaiting_batch")
        )
    ):
        enqueue("classify_mail", {"cycle": cycle}, dedupe_key=f"mailclassify:{cycle}")
    # And only when something a sweep reads has changed since the last one
    # started: otherwise it would decide everything exactly as before.
    if not _task_in_flight(
        "match_mail", ("pending", "running", "waiting")
    ) and mail_match.changed_since(mail_match.last_sweep_start()):
        enqueue("match_mail", {"cycle": cycle}, dedupe_key=f"mailmatch:{cycle}")
    # Its own kind and its own key, NOT folded into the sync. Dead-credential
    # detection is discovery-on-use, so if it only happened inside the sync
    # then a sync that stops running also stops noticing it cannot run: the
    # alarm wired to the thing it is alarming about.
    enqueue("probe_credentials", {"cycle": cycle}, dedupe_key=f"credprobe:{cycle}")


def _schedule_batch_poll(now: datetime.datetime) -> None:
    """One poll_batches task per BATCH_POLL_MINUTES bucket, and none while one
    is already queued or running.

    A poll is idempotent and stateless (it reports on whatever is open right
    now), so a second one waiting behind the first has nothing of its own to
    do, and eleven had piled up behind an hour of scraping. That is not merely
    wasteful: each holds a worker slot when it finally runs, and the thing it
    is competing with is the collection of batches that have already been
    paid for. "Has it run" and "has it been enqueued" are different
    questions, and scheduling on the second one re-queues work that is
    already in flight."""
    poll_bucket = _bucket_label(now, BATCH_POLL_MINUTES)
    if not _task_in_flight("poll_batches"):
        enqueue("poll_batches", {"cycle": poll_bucket}, dedupe_key=f"pollbatch:{poll_bucket}")


def _schedule_verification(cycle: str, ai_on: bool) -> None:
    """Hourly sweep for jobs the ingest pipeline left unverified (inline AI
    checks disabled fleet-side): closed+clearance in one batched call each.

    Its predicate (no closed/clearance verdict) stays true while a batch is in
    flight, so a second sweep would re-select the same jobs and pay again;
    tasks.verification.selection._in_flight excludes what a parked sweep already submitted.
    A parked sweep therefore does not block the next one: a straggling batch
    held the only sweep for 15 hours on 2026-10-08, and no new posting
    reached a board in that time. Only an unparked sweep (pending, running,
    waiting) does, so two never select at once."""
    if ai_on and not _task_in_flight("verify_new", ("pending", "running", "waiting")):
        enqueue("verify_new", {"cycle": cycle}, dedupe_key=f"verify:{cycle}")
