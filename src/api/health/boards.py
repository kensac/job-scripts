"""Detect failing pulls, empty feeds, and source admission problems."""

from __future__ import annotations

import logging
from typing import Any

from api import db, queue
from api.health.evidence import (
    MIN_CONTENT_SAMPLES,
    _int_from,
    _pct,
)

logger = logging.getLogger(__name__)

# Consecutive failed pulls before alerting. Three in a row is three hours of the same thing.
INGEST_FAILURE_STREAK = 3

# Below this many page fetches a worker's failure rate is noise.
MIN_FETCH_SAMPLES = 20

_ATS_BY_URL = """CASE
         WHEN url LIKE '%%greenhouse.io%%' OR url LIKE '%%gh_jid=%%' THEN 'greenhouse'
         WHEN url LIKE '%%lever.co%%' THEN 'lever'
         WHEN url LIKE '%%ashbyhq.com%%' THEN 'ashby'
         WHEN url LIKE '%%myworkdayjobs.com%%' THEN 'workday'
         WHEN url LIKE '%%smartrecruiters.com%%' THEN 'smartrecruiters'
       END"""


def _failing_ingests() -> list[dict[str, Any]]:
    # The fetch itself failing, pull after pull. One failure is a blip.
    # Read as a run rather than a window, because a failing board backs
    # off (queue.backing_off) and a daily board's third failure lands three
    # days after its first. A board that ran into
    # ingest_give_up_after_failures has been switched off by its last pull
    # (tasks.ingest), and says so until someone switches it back on or
    # deletes it: its postings are retired, which nobody should learn
    # from a board going quiet.
    found: list[dict[str, Any]] = []
    give_up = int(db.get_config("ingest_give_up_after_failures"))
    for name, r in sorted(queue.failure_runs(at_least=INGEST_FAILURE_STREAK).items()):
        error = (r["last_error"] or "")[:160]
        detail = {
            "source": name,
            "failures": r["failures"],
            "last_failed": r["last_failed"].isoformat(),
            "error": r["last_error"],
        }
        if r["active"]:
            found.append(
                {
                    "kind": "ingest_failing",
                    "subject": name,
                    "severity": "critical",
                    "message": (
                        f"the last {r['failures']} ingests of {name} all failed; it is "
                        f"switched off at {give_up}. Last error: {error}"
                    ),
                    "detail": detail,
                }
            )
        elif r["failures"] >= give_up:
            found.append(
                {
                    "kind": "source_switched_off",
                    "subject": name,
                    "severity": "warning",
                    "message": (
                        f"{name} is switched off and its last {r['failures']} pulls failed, "
                        f"the last at {r['last_failed']:%Y-%m-%d %H:%M} UTC, so its postings "
                        f"are retired. Last error: {error}. Fix its listings URL and switch "
                        "it back on, or delete it."
                    ),
                    "detail": detail,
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
        if r["fetched"] == 0 and (r["best_prior_fetched"] or 0) > 0:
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


_SITE_COUNTS = ("recent_total", "recent_ats", "base_total", "base_ats")
# The domain each system serves its own pages from: every Workday tenant or
# Greenhouse board on it is one site, as one resolver serves them all.
_ATS_DOMAINS = {
    "greenhouse": "greenhouse.io",
    "lever": "lever.co",
    "ashby": "ashbyhq.com",
    "workday": "myworkdayjobs.com",
    "smartrecruiters": "smartrecruiters.com",
}


def _bypassed_resolvers() -> list[dict[str, Any]]:
    # One applicant-tracking system's API path going quiet. When a resolver
    # stops returning text we fall back to chromium for that system's
    # postings, and ats_text_collapse only sees it per source, where an
    # aggregator mixes five systems. Grouped by system, a broken resolver is
    # one row.
    #
    # Read on the sites the resolver serves: the system's own domain, and a
    # company's own careers pages (?gh_jid=) only where last week they came
    # through the API. Pooled over every site, a quiet day's mix was the
    # signal: on 2026-11-30, 45 of Greenhouse's 106 postings were one
    # company's own pages, which never came through the API, and the pooled
    # share fell from 98% to 48% while greenhouse.io came through 32 times in
    # 33. Each site carries its own share from last week into today's count.
    sites: dict[tuple[str, str], dict[str, int]] = {}
    for r in db.query(
        f"""
        SELECT {_ATS_BY_URL} AS ats,
               regexp_replace(substring(lower(url) from '://([^/?#:]+)'), '^www[.]', '') AS host,
               COUNT(*) FILTER (WHERE created_at > now() - interval '24 hours') AS recent_total,
               COUNT(*) FILTER (WHERE created_at > now() - interval '24 hours'
                                AND method IN ('ats text', 'listing text')) AS recent_ats,
               COUNT(*) FILTER (WHERE created_at BETWEEN now() - interval '8 days'
                                AND now() - interval '24 hours') AS base_total,
               COUNT(*) FILTER (WHERE created_at BETWEEN now() - interval '8 days'
                                AND now() - interval '24 hours'
                                AND method IN ('ats text', 'listing text')) AS base_ats
        FROM page_fetches
        WHERE method IN ('ats text', 'listing text', 'scraped', 'static')
          AND created_at > now() - interval '8 days'
        GROUP BY 1, 2
        HAVING {_ATS_BY_URL} IS NOT NULL
        """
    ):
        domain = _ATS_DOMAINS[r["ats"]]
        host = r["host"] or ""
        site = domain if host == domain or host.endswith("." + domain) else host
        counts = sites.setdefault((r["ats"], site), dict.fromkeys(_SITE_COUNTS, 0))
        for key in _SITE_COUNTS:
            counts[key] += r[key]
    served: dict[str, list[tuple[str, dict[str, int]]]] = {}
    for (ats, site), c in sites.items():
        if c["base_total"] >= MIN_CONTENT_SAMPLES and c["base_ats"] * 2 >= c["base_total"]:
            served.setdefault(ats, []).append((site, c))
    found: list[dict[str, Any]] = []
    for ats, rows in served.items():
        recent_total = sum(c["recent_total"] for _, c in rows)
        if recent_total < MIN_CONTENT_SAMPLES:
            continue
        recent_ats = sum(c["recent_ats"] for _, c in rows)
        expected_ats = sum(c["recent_total"] * c["base_ats"] / c["base_total"] for _, c in rows)
        recent = _pct(recent_ats, recent_total)
        base = expected_ats / recent_total
        if base - recent < 0.4:
            continue
        seen = [
            {"site": site, **c, "base_share": round(c["base_ats"] / c["base_total"], 2)}
            for site, c in rows
            if c["recent_total"]
        ]
        found.append(
            {
                "kind": "resolver_bypassed",
                "subject": ats,
                "severity": "warning",
                "message": (
                    f"{ats} postings came from its API {recent:.0%} of the time in "
                    f"24h, where the same sites gave {base:.0%} over the prior week "
                    f"({recent_total} postings on {len(seen)} sites). The resolver "
                    "is failing and every one of them is going through the browser "
                    "instead."
                ),
                "detail": {
                    "ats": ats,
                    "recent_ats": recent_ats,
                    "recent_total": recent_total,
                    "expected_ats": round(expected_ats, 1),
                    "sites": seen,
                },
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
    return [
        *_failing_ingests(),
        *_never_produced_sources(),
        *_feed_and_pattern_anomalies(),
        *_failing_ingest_hosts(),
        *_failing_worker_fetches(),
        *_bypassed_resolvers(),
        *_unreached_sources(),
    ]
