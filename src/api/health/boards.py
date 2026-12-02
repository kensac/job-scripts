"""Detect failing pulls, empty feeds, and source admission problems."""

from __future__ import annotations

import datetime
import logging
import math
from collections import Counter
from typing import Any

from api import db, queue
from api.health.evidence import (
    MIN_CONTENT_SAMPLES,
    _int_from,
    _pct,
)
from core.fetching import boards

logger = logging.getLogger(__name__)

# Consecutive failed pulls before alerting. Three in a row is three hours of the same thing.
INGEST_FAILURE_STREAK = 3

# How far back a format's daily rate of boards beginning to fail is read,
# and how unlikely, as chance, a day's count must be to say the format broke.
# One in a thousand, judged hourly for each of the ~60 formats, expects a
# false alarm about once a fortnight at most; the 2026-11-14 breaks scored
# below one in a million.
FORMAT_BASELINE_DAYS = 30
FORMAT_SURPRISE = 1e-3

# Below this many page fetches a worker's failure rate is noise.
MIN_FETCH_SAMPLES = 20


def _streaks_reached(days: int) -> list[dict[str, Any]]:
    """Every failed pull of the last `days` that was the
    INGEST_FAILURE_STREAK-th of its run: the pulls before it, back to the
    start of the run, failed, and the one before those did not."""
    rows = db.query(
        """
        SELECT f.payload->>'source' AS source, f.created_at,
               ARRAY(SELECT p.status FROM tasks p
                     WHERE p.kind = 'ingest_source'
                       AND p.payload->>'source' = f.payload->>'source'
                       AND p.id < f.id AND p.status IN ('done', 'failed')
                       AND p.error IS DISTINCT FROM %(inactive)s
                     ORDER BY p.id DESC LIMIT %(streak)s) AS before
        FROM tasks f
        WHERE f.kind = 'ingest_source' AND f.status = 'failed'
          AND f.error IS DISTINCT FROM %(inactive)s
          AND f.created_at > now() - make_interval(days => %(days)s)
        """,
        {"inactive": queue.INACTIVE_SOURCE_ERROR, "days": days, "streak": INGEST_FAILURE_STREAK},
    )
    leading = INGEST_FAILURE_STREAK - 1
    return [
        r
        for r in rows
        if r["before"][:leading] == ["failed"] * leading
        and (len(r["before"]) == leading or r["before"][leading] != "failed")
    ]


def _poisson_tail(at_least: int, mean: float) -> float:
    """P(X >= at_least) for X ~ Poisson(mean)."""
    term, below = math.exp(-mean), 0.0
    for i in range(at_least):
        below += term
        term *= mean / (i + 1)
    return max(0.0, 1.0 - below)


def _formats_failing_together(runs: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    # Boards of one format failing together: the format's reader or the
    # platform behind it broke, not each board. On 2026-11-13 and 11-14, 327
    # Workday boards and 23 SuccessFactors boards began failing; the ones
    # that reached three failures each opened a critical alert of their own,
    # and the host check saw none of it, because every tenant is its own host.
    #
    # Judged against the format's own churn. Its boards reach
    # INGEST_FAILURE_STREAK failures in a row every so often (a company
    # leaves the system, a board's URL moves), at a daily rate read from the
    # last FORMAT_BASELINE_DAYS and smoothed by one, so a format that has not
    # failed lately is not read as one that cannot. The boards counted are
    # those failing now, each from the moment it reached the streak: the bar
    # a single board's alert uses, so a pull that fails once and recovers
    # counts on neither side. For each such moment, the count that reached it
    # since is held against what the rate expects over that stretch (a day at
    # least) as a Poisson count, and the format fires when the least likely
    # is below FORMAT_SURPRISE. Every moment, not a fixed window, keeps a
    # break open while its boards stay broken and closes it as they recover.
    # Replayed hourly over the 45 days to 2026-12-01, it fired for those two
    # breaks (2026-11-14 and the Workday tail on 11-15) and nothing else.
    # One board is never "together".
    now_row = db.query_one("SELECT now() AS now")
    assert now_row is not None
    now = now_row["now"]
    format_of = {
        r["name"]: boards.format_for_url(r["listings_url"]).name
        for r in db.query("SELECT name, listings_url FROM sources")
    }
    daily: Counter[str] = Counter()
    for r in _streaks_reached(FORMAT_BASELINE_DAYS):
        if r["source"] in format_of:
            daily[format_of[r["source"]]] += 1
    failing: dict[str, list[tuple[datetime.datetime, str]]] = {}
    for name, r in runs.items():
        if r["active"] and name in format_of:
            reached = r["failed_at"][INGEST_FAILURE_STREAK - 1]
            failing.setdefault(format_of[name], []).append((reached, name))
    found: list[dict[str, Any]] = []
    for board_format, began in sorted(failing.items()):
        rate = (daily[board_format] + 1) / FORMAT_BASELINE_DAYS
        began.sort(reverse=True)
        best: tuple[float, int, float] | None = None
        for count, (since, _) in enumerate(began, 1):
            days = max(1.0, (now - since).total_seconds() / 86400)
            chance = _poisson_tail(count, rate * days)
            if count >= 2 and (best is None or chance < best[0]):
                best = (chance, count, days)
        if best is None or best[0] >= FORMAT_SURPRISE:
            continue
        chance, count, days = best
        names = sorted(name for _, name in began[:count])
        found.append(
            {
                "kind": "ingest_format_failing",
                "subject": board_format,
                "severity": "critical",
                "message": (
                    f"{count} {board_format} boards came to fail {INGEST_FAILURE_STREAK} "
                    f"pulls in a row within {days:.1f} days and are failing still, where "
                    f"the format averages {rate:.2f} such boards a day: "
                    f"{', '.join(names[:10])}{', ...' if count > 10 else ''}. "
                    f"Last error: {(runs[names[0]]['last_error'] or '')[:160]}. "
                    "The format's reader or the platform changed; one fix covers them all."
                ),
                "detail": {
                    "format": board_format,
                    "sources": names,
                    "daily_starts": round(rate, 2),
                    "days": round(days, 2),
                    "chance": chance,
                    "errors": {n: runs[n]["last_error"] for n in names},
                },
            }
        )
    return found


def _failing_ingests(runs: dict[str, dict[str, Any]], covered: set[str]) -> list[dict[str, Any]]:
    # The fetch itself failing, pull after pull. One failure is a blip.
    # Read as a run rather than a window, because a failing board backs
    # off (queue.backing_off) and a daily board's third failure lands three
    # days after its first.
    #
    # One board failing is a warning: it costs that board's postings, and the
    # fix is that board's URL, which waits for the daily digest. What is
    # urgent is many failing for one reason, which _formats_failing_together
    # and _failing_ingest_hosts say once; the boards they name are theirs.
    # 82 per-board criticals were mailed on arrival in the 30 days to
    # 2026-12-01, 25 of them two format breaks.
    #
    # A board that ran into ingest_give_up_after_failures has been switched
    # off by its last pull (tasks.ingest), and stays on one standing list
    # until someone switches it back on or deletes it: its postings are
    # retired, which nobody should learn from a board going quiet. One list,
    # not an alert each: 81 were open on 2026-12-01, 79 of them for over a
    # week, every one a cleanup and none an incident.
    found: list[dict[str, Any]] = []
    give_up = int(db.get_config("ingest_give_up_after_failures"))
    switched_off: list[str] = []
    for name, r in sorted(runs.items()):
        if r["active"]:
            if name in covered:
                continue
            found.append(
                {
                    "kind": "ingest_failing",
                    "subject": name,
                    "severity": "warning",
                    "message": (
                        f"the last {r['failures']} ingests of {name} all failed; it is "
                        f"switched off at {give_up}. Last error: {(r['last_error'] or '')[:160]}"
                    ),
                    "detail": {
                        "source": name,
                        "failures": r["failures"],
                        "last_failed": r["last_failed"].isoformat(),
                        "error": r["last_error"],
                    },
                }
            )
        elif r["failures"] >= give_up:
            switched_off.append(name)
    if switched_off:
        found.append(
            {
                "kind": "sources_switched_off",
                "subject": "boards",
                "severity": "warning",
                "message": (
                    f"{len(switched_off)} boards were switched off after {give_up} failed "
                    f"pulls in a row, and their postings are retired: "
                    f"{', '.join(switched_off[:10])}{', ...' if len(switched_off) > 10 else ''}. "
                    "Fix each listings URL and switch it back on, or delete it."
                ),
                "detail": {
                    "sources": switched_off,
                    "errors": {n: runs[n]["last_error"] for n in switched_off},
                },
            }
        )
    return found


def _never_produced_sources() -> list[dict[str, Any]]:
    # A board that pulls fine and has never listed a posting. Not a
    # failure: an empty pull may be a company with no open roles, and
    # switching it off would miss the day it posts one, for about one
    # request a day. But pulled forever unseen, it is a slug that never
    # matched anything; 105 such boards on 2026-10-04. One alert for the
    # set, since each is a cleanup and not an incident.
    never = [
        r["source"]
        for r in db.query(
            f"""
            WITH pulls AS (
                SELECT payload->>'source' AS source,
                       max({_int_from("progress", "fetched")}) AS most
                FROM tasks
                WHERE kind = 'ingest_source' AND status = 'done' AND progress ? 'fetched'
                  AND created_at > now() - interval '8 days'
                GROUP BY 1
            )
            SELECT p.source FROM pulls p JOIN sources s ON s.name = p.source AND s.active
            WHERE p.most = 0 AND s.created_at < now() - interval '7 days'
              AND NOT EXISTS (SELECT 1 FROM jobs j WHERE j.source = p.source)
              AND NOT EXISTS (SELECT 1 FROM listings l WHERE l.source = p.source)
            ORDER BY p.source
            """
        )
    ]
    if not never:
        return []
    return [
        {
            "kind": "sources_never_produced",
            "subject": "boards",
            "severity": "warning",
            "message": (
                f"{len(never)} switched-on boards older than a week pulled fine for the "
                "last 8 days, listed nothing, and have never put a posting in the "
                f"catalog: {', '.join(never[:10])}{', ...' if len(never) > 10 else ''}. "
                "Check each listings URL; an empty board may only have no open roles."
            ),
            "detail": {"sources": never},
        }
    ]


def _feed_and_pattern_anomalies() -> list[dict[str, Any]]:
    """A fetch that succeeded and returned nothing, or a title pattern that
    admits every title or none, judged on each board's latest ingest of the
    last day. Only for a board that has produced before: a board that never
    has is 'never produced' on the admin list, not an alert."""
    found: list[dict[str, Any]] = []
    for r in db.query(
        f"""
        WITH ingests AS (
            SELECT payload->>'source' AS source, id, finished_at,
                   {_int_from("progress", "fetched")} AS fetched,
                   {_int_from("progress", "kept")} AS kept,
                   COALESCE((progress->>'pattern_enforced')::boolean, true)
                       AS pattern_enforced
            FROM tasks
            WHERE kind = 'ingest_source' AND status = 'done'
              AND progress ? 'fetched'
              AND created_at > now() - interval '8 days'
        ),
        latest AS (
            SELECT DISTINCT ON (source) source, fetched, kept, pattern_enforced, finished_at
            FROM ingests ORDER BY source, finished_at DESC
        )
        SELECT l.source, l.fetched, l.kept, l.pattern_enforced, l.finished_at, s.title_pattern,
               (SELECT max(i.fetched) FROM ingests i
                WHERE i.source = l.source AND i.finished_at < now() - interval '24 hours')
                   AS best_prior_fetched,
               (SELECT max(i.kept) FROM ingests i
                WHERE i.source = l.source AND i.finished_at < now() - interval '24 hours')
                   AS best_prior_kept
        FROM latest l JOIN sources s ON s.name = l.source AND s.active
        WHERE l.finished_at > now() - interval '24 hours'
        """
    ):
        # A board that listed a handful and now lists none is usually a
        # company with no open roles: 124 of the 173 empty-feed alerts in the
        # 30 days to 2026-12-01 were boards of five postings or fewer. Below
        # MIN_CONTENT_SAMPLES, emptiness says nothing about the feed.
        if r["fetched"] == 0 and (r["best_prior_fetched"] or 0) >= MIN_CONTENT_SAMPLES:
            prior = r["best_prior_fetched"]
            found.append(
                {
                    "kind": "source_feed_empty",
                    "subject": r["source"],
                    "severity": "warning",
                    "message": (
                        f"{r['source']} fetched fine and returned 0 postings; it returned "
                        f"{prior} within the prior week. This may mean there are no open "
                        "roles, or the feed or parser changed; emptiness alone cannot distinguish them."
                    ),
                    "detail": dict(r),
                }
            )
        elif (
            r["pattern_enforced"]
            and r["fetched"] >= 50
            and r["kept"] == r["fetched"]
            and r["title_pattern"]
        ):
            found.append(
                {
                    "kind": "source_pattern_admits_all",
                    "subject": r["source"],
                    "severity": "warning",
                    "message": (
                        f"{r['source']} returned {r['fetched']} postings and its title "
                        "pattern admitted every one. A pattern that drops nothing on a "
                        "company board is a pattern that stopped matching, and every "
                        "admitted posting is paid for."
                    ),
                    "detail": dict(r),
                }
            )
        elif (
            r["fetched"] > 0
            and r["kept"] == 0
            and r["pattern_enforced"]
            and r["title_pattern"]
            # A board that admitted one or two roles last week and none this
            # week has had them filled, not its pattern broken. At 2,293
            # boards that churn held 18 warnings open at once (2026-09-05).
            and (r["best_prior_kept"] or 0) >= 5
        ):
            found.append(
                {
                    "kind": "source_pattern_excludes_all",
                    "subject": r["source"],
                    "severity": "warning",
                    "message": (
                        f"{r['source']} returned {r['fetched']} postings and its title "
                        f"pattern admitted none; it admitted {r['best_prior_kept']} within "
                        "the prior week."
                    ),
                    "detail": dict(r),
                }
            )
    return found


def _failing_ingest_hosts() -> list[dict[str, Any]]:
    # Ingests failing against one upstream host, whichever boards they were.
    # 143 Workable boards failed on one per-address limit on 2026-09-05 and
    # each looked like its own transient failure; the host was the story.
    found: list[dict[str, Any]] = []
    for r in db.query(
        """
        SELECT substring(s.listings_url from '//([^/]+)') AS host,
               COUNT(*) AS recent_total,
               COUNT(*) FILTER (WHERE t.status = 'failed') AS recent_failed,
               COUNT(DISTINCT t.payload->>'source') FILTER (WHERE t.status = 'failed')
                   AS boards_failed,
               max(t.error) FILTER (WHERE t.status = 'failed') AS sample_error
        FROM tasks t JOIN sources s ON s.name = t.payload->>'source'
        WHERE t.kind = 'ingest_source' AND t.status IN ('done', 'failed')
          AND t.created_at > now() - interval '24 hours'
        GROUP BY 1
        """
    ):
        if r["recent_failed"] < 10 or _pct(r["recent_failed"], r["recent_total"]) < 0.25:
            continue
        found.append(
            {
                "kind": "ingest_host_failing",
                "subject": r["host"],
                "severity": "warning",
                "message": (
                    f"{r['recent_failed']} of {r['recent_total']} ingests against {r['host']} "
                    f"failed in 24h across {r['boards_failed']} boards; last error: "
                    f"{(r['sample_error'] or '')[:120]}"
                ),
                "detail": dict(r),
            }
        )
    return found


def _failing_worker_fetches() -> list[dict[str, Any]]:
    # One worker's page fetches failing where they used to land: the
    # egress-blocked signature, per fleet host rather than per site.
    # Relative to the worker's own prior week, like extraction_failing.
    found: list[dict[str, Any]] = []
    for r in db.query(
        f"""
        SELECT worker,
               COALESCE(sum(COALESCE({_int_from("progress", "cached")}, 0) + COALESCE({_int_from("progress", "fetch_failed")}, 0))
                   FILTER (WHERE finished_at > now() - interval '24 hours'), 0) AS recent_total,
               COALESCE(sum({_int_from("progress", "fetch_failed")})
                   FILTER (WHERE finished_at > now() - interval '24 hours'), 0) AS recent_failed,
               COALESCE(sum(COALESCE({_int_from("progress", "cached")}, 0) + COALESCE({_int_from("progress", "fetch_failed")}, 0))
                   FILTER (WHERE finished_at BETWEEN now() - interval '8 days'
                           AND now() - interval '24 hours'), 0) AS base_total,
               COALESCE(sum({_int_from("progress", "fetch_failed")})
                   FILTER (WHERE finished_at BETWEEN now() - interval '8 days'
                           AND now() - interval '24 hours'), 0) AS base_failed
        FROM tasks
        WHERE kind = 'ingest_source' AND status = 'done' AND worker IS NOT NULL
          AND progress ? 'fetch_failed'
          AND created_at > now() - interval '8 days'
        GROUP BY worker
        """
    ):
        if r["recent_total"] < MIN_FETCH_SAMPLES or r["base_total"] < MIN_FETCH_SAMPLES:
            continue
        recent = _pct(r["recent_failed"], r["recent_total"])
        base = _pct(r["base_failed"], r["base_total"])
        if recent - base >= 0.25 and recent >= 0.5:
            found.append(
                {
                    "kind": "worker_fetches_failing",
                    "subject": r["worker"],
                    "severity": "warning",
                    "message": (
                        f"{r['recent_failed']} of {r['recent_total']} page fetches on "
                        f"{r['worker']} failed in 24h ({recent:.0%}, up from {base:.0%} over "
                        "the prior week) across every board it ingested. The other workers "
                        "are the control: if they are fine, this host's egress is being refused."
                    ),
                    "detail": dict(r),
                }
            )
    return found


def _unreached_sources() -> list[dict[str, Any]]:
    # A switched-on board that reaches nobody: no person holds it (picked or
    # through a bundle) and no managed board reads it. Adding a board puts it
    # in no bundle, so it is pulled every cycle for no one. On 2026-10-15 that
    # was all 199 boards added on 2026-10-05 (Amazon, Apple, Microsoft among
    # them), unnoticed for ten days. A day's grace lets the person adding it
    # place it first.
    unreached = [
        r["name"]
        for r in db.query(
            """
            SELECT s.name FROM sources s
            WHERE s.active AND s.created_at < now() - interval '1 day'
              AND NOT EXISTS (SELECT 1 FROM user_source_set u WHERE u.source = s.name)
              AND NOT EXISTS (SELECT 1 FROM managed_board_sources m WHERE m.source = s.name)
            ORDER BY s.name
            """
        )
    ]
    if not unreached:
        return []
    return [
        {
            "kind": "sources_unreached",
            "subject": "boards",
            "severity": "warning",
            "message": (
                f"{len(unreached)} switched-on boards reach no person and no managed "
                f"board: {', '.join(unreached[:10])}{', ...' if len(unreached) > 10 else ''}. "
                "Add each to a bundle, or switch it off."
            ),
            "detail": {"sources": unreached},
        }
    ]


def _detect_boards() -> list[dict[str, Any]]:
    """The ways a board stops delivering without anything reporting an error.

    Each reads the counts an ingest leaves on its task (fetched, kept, cached,
    fetch_failed), which is the only record of what one fetch of a feed saw.
    A board can be 'done' every hour and contribute nothing: the feed moved
    and returns an empty table, the title pattern admits no title, a worker's
    IP is being refused. The admin list shows last_new_posting_at, which goes
    quiet for a healthy mirror too, so it cannot tell these apart.
    """
    runs = queue.failure_runs(at_least=INGEST_FAILURE_STREAK)
    formats = _formats_failing_together(runs)
    covered = {name for f in formats for name in f["detail"]["sources"]}
    return [
        *formats,
        *_failing_ingests(runs, covered),
        *_never_produced_sources(),
        *_feed_and_pattern_anomalies(),
        *_failing_ingest_hosts(),
        *_failing_worker_fetches(),
        *_unreached_sources(),
    ]
