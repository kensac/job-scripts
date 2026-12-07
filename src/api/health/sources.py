"""Per source, the last 24h against the preceding week."""

from __future__ import annotations

import logging
from typing import Any

from api import db
from api.health.evidence import (
    FRESH_CHECK_WINDOW,
    MAX_PER_COMPANY,
    MIN_CONTENT_SAMPLES,
    MIN_SAMPLES,
    _pct,
)
from core import page_fetches
from core.checks import POSTING_CHECK_NAMES

logger = logging.getLogger(__name__)


_ATS_BY_URL = """CASE
         WHEN url LIKE '%%greenhouse.io%%' OR url LIKE '%%gh_jid=%%' THEN 'greenhouse'
         WHEN url LIKE '%%lever.co%%' THEN 'lever'
         WHEN url LIKE '%%ashbyhq.com%%' THEN 'ashby'
         WHEN url LIKE '%%myworkdayjobs.com%%' THEN 'workday'
         WHEN url LIKE '%%smartrecruiters.com%%' THEN 'smartrecruiters'
       END"""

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
        counts = sites.setdefault(
            (r["ats"], _site(r["ats"], r["host"])), dict.fromkeys(_SITE_COUNTS, 0)
        )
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
                "severity": "critical",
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


def _site(ats: str | None, host: str | None) -> str:
    """The site one resolver serves a posting from: the system's own domain
    for every tenant or board on it, otherwise the posting's host."""
    host = host or ""
    domain = _ATS_DOMAINS.get(ats or "")
    if domain and (host == domain or host.endswith("." + domain)):
        return domain
    return host


def _ats_text_collapses(bypassed: set[str]) -> list[dict[str, Any]]:
    # The ATS text path silently breaking for one source. When a resolver
    # stops returning usable text we fall back to chromium, so the share
    # collapses long before anything is visibly wrong.
    #
    # A source whose recent postings mostly go through a resolver that
    # resolver_bypassed already names is that alert's, not one of its own:
    # Workday's break of 2026-11-16 opened 142 critical collapses on
    # 2026-11-20 and 11-21, 138 of them boards with 99% Workday postings,
    # each mailed, beside the one alert that named the cause.
    #
    # Each site carries its own share from last week into today's count, as
    # in _bypassed_resolvers. An aggregator links many systems, and pooled
    # over them a day's mix read as a collapse: on 2026-12-06 the internships
    # list added 61 postings on three SuccessFactors career sites (Skyworks,
    # Colgate, TE), which have no resolver and were read without the browser
    # as always, and the pooled share fell from 83% to 3% while the two
    # postings on sites with a resolver came through it. A site with no
    # postings last week has no share to expect, so it is left out of today's
    # count; a new tenant of a system with a resolver is on that system's
    # domain, which has one.
    sources: dict[str, dict[str, dict[str, int]]] = {}
    for r in db.query(
        f"""
        SELECT j.source, {_ATS_BY_URL.replace("url", "q.url")} AS ats,
               regexp_replace(substring(lower(q.url) from '://([^/?#:]+)'), '^www[.]', '')
                   AS host,
               COUNT(*) FILTER (WHERE q.created_at > now() - interval '24 hours') AS recent_total,
               -- The board's own API text, whether the listing call carried
               -- it ("listing text", since #331) or the resolver fetched it
               -- ("ats text"). Counting only the resolver read the listing
               -- path taking over as a collapse: gh_point72, 98 to 47 percent,
               -- 2026-09-06, with 58 of 100 rows being listing text.
               COUNT(*) FILTER (WHERE q.created_at > now() - interval '24 hours'
                                AND q.method IN ('ats text', 'listing text')) AS recent_ats,
               COUNT(*) FILTER (WHERE q.created_at BETWEEN now() - interval '8 days'
                                AND now() - interval '24 hours') AS base_total,
               COUNT(*) FILTER (WHERE q.created_at BETWEEN now() - interval '8 days'
                                AND now() - interval '24 hours'
                                AND q.method IN ('ats text', 'listing text')) AS base_ats
        FROM page_fetches q JOIN jobs j ON j.url = q.url
        -- Only rows that record where the text CAME from. Other writers
        -- (pittcsc's, labelled 'unknown') log a fetch with no origin,
        -- and counting those in the denominator silently buries the ATS
        -- share far below the `base >= 0.30` floor, which is why this
        -- detector had never once fired.
        WHERE q.method IN ('ats text', 'listing text', 'scraped', 'static')
          AND q.created_at > now() - interval '8 days'
          -- Backlog sweeps and live ingest are different populations with
          -- different ATS-text shares, so comparing a backfill-heavy baseline
          -- against a live-traffic window invents a collapse (it does exactly
          -- that today, in the direction the old gate did NOT anticipate:
          -- backfilled jobs resolve to ATS text MORE often, not less).
          -- Excluding them beats suppressing the detector wholesale.
          AND q.created_at - j.created_at < %(fresh_window)s::interval
        GROUP BY 1, 2, 3
        """,
        {"fresh_window": FRESH_CHECK_WINDOW},
    ):
        sites = sources.setdefault(r["source"], {})
        counts = sites.setdefault(
            _site(r["ats"], r["host"]), dict.fromkeys((*_SITE_COUNTS, "recent_bypassed"), 0)
        )
        for key in _SITE_COUNTS:
            counts[key] += r[key]
        if r["ats"] in bypassed:
            counts["recent_bypassed"] += r["recent_total"]
    found: list[dict[str, Any]] = []
    for source, sites in sources.items():
        total = {
            key: sum(c[key] for c in sites.values()) for key in (*_SITE_COUNTS, "recent_bypassed")
        }
        if total["recent_bypassed"] * 2 > total["recent_total"]:
            continue
        known = [c for c in sites.values() if c["base_total"]]
        recent_total = sum(c["recent_total"] for c in known)
        if recent_total < MIN_CONTENT_SAMPLES or total["base_total"] < MIN_CONTENT_SAMPLES:
            continue
        # Only meaningful if the source actually relied on ATS text before.
        if _pct(total["base_ats"], total["base_total"]) < 0.30:
            continue
        recent_ats = sum(c["recent_ats"] for c in known)
        expected_ats = sum(c["recent_total"] * c["base_ats"] / c["base_total"] for c in known)
        recent = _pct(recent_ats, recent_total)
        base = expected_ats / recent_total
        if recent >= base * 0.5:
            continue
        found.append(
            {
                "kind": "ats_text_collapse",
                "subject": source,
                "severity": "critical",
                "message": (
                    f"ATS text share for {source} fell from {base:.0%} to {recent:.0%} "
                    f"on the sites it came through last week ({recent_total} postings). "
                    "The resolver is probably broken and we're paying to scrape instead."
                ),
                "detail": {
                    "source": source,
                    **total,
                    "recent_known_total": recent_total,
                    "recent_known_ats": recent_ats,
                    "expected_ats": round(expected_ats, 1),
                },
            }
        )
    return found


def _verdict_rate_spikes() -> list[dict[str, Any]]:
    # Verdict-rate shifts on FIRST-EVER checks only. Re-checks flipping to
    # closed is the system working. Postings expire, and a sweep that newly
    # covers a backlog of old jobs will legitimately reject a lot of them at
    # once. Mixing the two makes coverage changes look like breakage (it did:
    # the first live alert was a reverify backlog on a board whose postings
    # expire in ~2 days). What genuinely indicates something upstream broke
    # is FRESHLY-SEEN jobs being classified closed at an unusual rate.
    #
    # Two confounds survive the first-ever restriction and are handled in the
    # CTE: backlog sweeps hand OLD jobs their first check (FRESH_CHECK_WINDOW),
    # and one employer's bulk drop is one decision rather than N independent
    # samples (MAX_PER_COMPANY). Both are applied per window so the recent and
    # baseline rates stay comparable.
    found: list[dict[str, Any]] = []
    for r in db.query(
        """
        WITH firsts AS (
            SELECT j.source, q.check_type, q.status,
                   q.created_at > now() - interval '24 hours' AS is_recent,
                   ROW_NUMBER() OVER (
                       PARTITION BY j.source, q.check_type, COALESCE(q.company, ''),
                                    q.created_at > now() - interval '24 hours'
                       ORDER BY q.id
                   ) AS company_rank
            FROM verdicts q JOIN jobs j ON j.url = q.url
            WHERE q.check_type = ANY(%(posting_checks)s)
              AND q.created_at > now() - interval '8 days'
              AND q.created_at - j.created_at
                  < %(fresh_window)s::interval
              AND NOT EXISTS (
                SELECT 1 FROM verdicts p
                WHERE p.url = q.url AND p.check_type = q.check_type
                  AND p.id < q.id)
        )
        SELECT source, check_type,
               COUNT(*) FILTER (WHERE is_recent) AS recent_total,
               COUNT(*) FILTER (WHERE is_recent AND status = 'rejected') AS recent_rejected,
               COUNT(*) FILTER (WHERE NOT is_recent) AS base_total,
               COUNT(*) FILTER (WHERE NOT is_recent AND status = 'rejected') AS base_rejected
        FROM firsts WHERE company_rank <= %(cap)s
        GROUP BY source, check_type
        """,
        {
            "fresh_window": FRESH_CHECK_WINDOW,
            "cap": MAX_PER_COMPANY,
            "posting_checks": list(POSTING_CHECK_NAMES),
        },
    ):
        if r["recent_total"] < MIN_SAMPLES or r["base_total"] < MIN_SAMPLES:
            continue
        recent = _pct(r["recent_rejected"], r["recent_total"])
        base = _pct(r["base_rejected"], r["base_total"])
        if recent - base >= 0.25 and recent >= 0.35:
            found.append(
                {
                    "kind": f"{r['check_type']}_rate_spike",
                    "subject": r["source"],
                    "severity": "critical",
                    "message": (
                        f"{r['check_type']} rejection rate for newly-seen {r['source']} jobs "
                        f"jumped from {base:.0%} to {recent:.0%} over {r['recent_total']} "
                        f"first-time checks (max {MAX_PER_COMPANY} per company). Jobs are "
                        "being written off on arrival, so suspect the input text before "
                        "believing the verdicts."
                    ),
                    "detail": dict(r),
                }
            )
    return found


def _failing_extractions() -> list[dict[str, Any]]:
    # Extraction failures concentrated on one host: the bot-wall signature.
    # Relative to the host's own prior week, not an absolute rate. A site
    # that has always failed 60% is a known cost of doing business, and an
    # alert that fires forever on it is one the reader learns to skip. What
    # matters is a host that STARTED failing.
    found: list[dict[str, Any]] = []
    for r in db.query(
        """
        SELECT substring(url from '//([^/]+)') AS host,
               COUNT(*) FILTER (WHERE created_at > now() - interval '24 hours') AS recent_total,
               COUNT(*) FILTER (WHERE created_at > now() - interval '24 hours'
                                AND status = 'failed') AS recent_failed,
               COUNT(*) FILTER (WHERE created_at BETWEEN now() - interval '8 days'
                                AND now() - interval '24 hours') AS base_total,
               COUNT(*) FILTER (WHERE created_at BETWEEN now() - interval '8 days'
                                AND now() - interval '24 hours' AND status = 'failed') AS base_failed
        FROM page_fetches
        WHERE created_at > now() - interval '8 days'
          -- Stopped short of the browser on a host without one: the site
          -- refused nothing (postings_need_browser reports these).
          AND method IS DISTINCT FROM %(needs_browser)s
        GROUP BY 1
        """,
        {"needs_browser": page_fetches.NEEDS_BROWSER},
    ):
        if r["recent_total"] < 20 or r["base_total"] < 20:
            continue
        recent = _pct(r["recent_failed"], r["recent_total"])
        base = _pct(r["base_failed"], r["base_total"])
        if recent - base >= 0.25 and recent >= 0.5:
            found.append(
                {
                    "kind": "extraction_failing",
                    "subject": r["host"],
                    "severity": "warning",
                    "message": (
                        f"{r['recent_failed']} of {r['recent_total']} fetches from {r['host']} "
                        f"failed in 24h ({recent:.0%}, up from {base:.0%} over the prior week). "
                        "Blocked, or the page shape changed."
                    ),
                    "detail": dict(r),
                }
            )
    return found


def _unread_without_browser() -> list[dict[str, Any]]:
    # Postings a worker left unread because its host runs without the
    # browser (JOBTRACKER_BROWSER_FETCH=0, page_fetches.NEEDS_BROWSER). Not a
    # failure of the site and not one of the fleet, but a gap a person sees
    # as boards whose postings never get checked, so it is said rather than
    # left to look like silence. One alert for the set, since it is one
    # decision about the fleet, not one per board.
    # Only a posting no fetch has read since: in a fleet where other hosts
    # run the browser, those read most of what a small host left.
    rows = db.query(
        """
        SELECT j.source, count(DISTINCT f.url) AS postings
        FROM page_fetches f JOIN jobs j ON j.url = f.url
        WHERE f.created_at > now() - interval '24 hours' AND f.method = %(needs_browser)s
          AND NOT EXISTS (SELECT 1 FROM page_fetches later
                          WHERE later.url = f.url AND later.id > f.id
                            AND later.status = 'passed')
        GROUP BY 1 ORDER BY 2 DESC, 1
        """,
        {"needs_browser": page_fetches.NEEDS_BROWSER},
    )
    if not rows:
        return []
    total = sum(r["postings"] for r in rows)
    named = ", ".join(f"{r['source']} ({r['postings']})" for r in rows[:10])
    return [
        {
            "kind": "postings_need_browser",
            "subject": "boards",
            "severity": "warning",
            "message": (
                f"{total} postings from {len(rows)} boards are unread: the worker that "
                f"fetched them in the last 24h runs without the browser: {named}"
                f"{', ...' if len(rows) > 10 else ''}. Their pages are read only in a "
                "browser, so nothing is checked against their text until a worker with "
                "the memory for one runs it (JOBTRACKER_BROWSER_FETCH)."
            ),
            "detail": {"postings": {r["source"]: r["postings"] for r in rows}},
        }
    ]


def _invalid_oauth_tokens() -> list[dict[str, Any]]:
    # A stored mailbox credential the provider has rejected. Nothing else in
    # the system surfaces this: mail ingest simply stops finding anything,
    # which is indistinguishable from a quiet week. The OAuth client is in
    # Testing mode with a restricted scope, so Google expires its refresh
    # tokens after seven days and this is expected to fire on that cadence -
    # it is the reconnect prompt, not a symptom of a bug.
    found: list[dict[str, Any]] = []
    for r in db.query(
        """
        SELECT t.user_id, t.provider, t.account_email, t.invalid_reason,
               u.email AS user_email,
               date_trunc('second', now() - t.invalid_at)::text AS dead_for
        FROM user_oauth_tokens t JOIN users u ON u.id = t.user_id
        WHERE t.invalid_at IS NOT NULL
        """
    ):
        mailbox = r["account_email"] or r["user_email"] or f"user {r['user_id']}"
        found.append(
            {
                "kind": "oauth_token_invalid",
                # Per (provider, user) rather than per mailbox: the address is
                # nullable, and the alert must still be unique without it.
                "subject": f"{r['provider']}:{r['user_id']}",
                "severity": "warning",
                "message": (
                    f"{r['provider']} access for {mailbox} was rejected "
                    f"{r['dead_for']} ago ({r['invalid_reason']}). Mail ingest is "
                    "stopped until it is reconnected in tracker settings."
                ),
                "detail": dict(r),
            }
        )
    return found


def _parked_batches() -> list[dict[str, Any]]:
    # A task parked on a provider batch, past the provider's own guarantee.
    #
    # This matters more now that every batched sweep refuses to start while one
    # of its own is in flight. That guard stops double payment and converts a
    # stuck task into a SILENT stall: the sweep simply never runs again, and
    # nothing else says so. comp, requirements and mail classification have had
    # that property for a while and verify_new now has it too.
    #
    # The threshold is the completion window of the vendor holding each of the
    # task's batches (core.batch.completion_window_seconds), the longest of
    # them when it waits on several, rather than a picked number of hours.
    # Inside it, waiting is what a batch is supposed to do; past it, the vendor
    # has broken its own promise AND poll_batches has failed to give up on it,
    # which is two things wrong at once. A Gemini batch is allowed its 48 hours.
    from core.batch import completion_window_seconds

    by_kind: dict[str, dict[str, Any]] = {}
    for r in db.query(
        """
        SELECT kind, payload->'batch_ids' AS ids,
               EXTRACT(epoch FROM now() - COALESCE(started_at, created_at)) AS secs
        FROM tasks
        WHERE status = 'awaiting_batch'
        """
    ):
        ids = list(r["ids"] or [])
        window = max(
            (completion_window_seconds(b) for b in ids), default=completion_window_seconds()
        )
        secs = float(r["secs"] or 0)
        if secs <= window:
            continue
        kind = by_kind.setdefault(r["kind"], {"parked": 0, "oldest_secs": 0.0, "window": 0})
        kind["parked"] += 1
        kind["oldest_secs"] = max(kind["oldest_secs"], secs)
        kind["window"] = max(kind["window"], window)
    found: list[dict[str, Any]] = []
    for name, r in by_kind.items():
        hours = r["oldest_secs"] / 3600
        found.append(
            {
                "kind": "batch_parked_too_long",
                "subject": name,
                "severity": "critical",
                "message": (
                    f"{r['parked']} {name} task(s) have been waiting on a provider "
                    f"batch for up to {hours:.0f}h, past the {r['window'] / 3600:.0f}h completion "
                    "window. The sweep does not start another while one is in flight, so "
                    "this task is not running at all."
                ),
                "detail": {
                    "kind": name,
                    "parked": r["parked"],
                    "oldest_hours": round(hours, 1),
                },
            }
        )
    return found


def _whole_failed_batches(window: int) -> list[dict[str, Any]]:
    # A batch is submitted whole and fails whole, so failed_count = requests is
    # a DIFFERENT event from some requests failing: it means the submission was
    # rejected on grounds that applied to every request in it (an unsupported
    # reasoning_effort, a model that will not take the schema), not that some
    # inputs were bad. That distinction is the threshold - there is no picked
    # failure rate here, because the two cases have different causes and only
    # this one is certainly a defect.
    #
    # Nothing else reports it. The task finishes 'done' with no error, because
    # collection succeeded at collecting nothing: on 2026-09-02 a 499-request
    # mail_classify batch failed every request and its task closed clean, which
    # is the same summary-line-is-not-the-measurement shape as a clean exit
    # reading as success. Zero tokens and zero cost are then CORRECT - nothing
    # ran - so the spend ledger cannot see it either.
    #
    # Bounded to one completion window for the same reason the parked detector
    # uses it: inside that window the work can still be resubmitted, so the
    # alert is actionable. Older ones are history and would alarm forever. The
    # OpenAI window serves every vendor here: a whole failure is a rejection at
    # submission, so the bound says how recent the alert is, not when a vendor
    # gives up on a batch.
    #
    # And bounded by the purpose's own recovery: a whole failure that a later
    # batch for the same purpose survived is fixed, whatever fixed it, and an
    # alert that outlives its fix by the rest of the window trains the reader
    # to wait it out. On 2026-09-04 requirements failed whole on gpt-5-nano
    # from 07:00 to 16:00 and succeeded on the sanctioned model from 17:00;
    # the alert stayed open past 19:00 on the morning's batches alone.
    #
    # The message carries the provider's reason where one was stored
    # (ai_batch_errors, the most frequent text): "rejected" alone left the
    # 21,525-request failure unanswerable.
    found: list[dict[str, Any]] = []
    for r in db.query(
        """
        WITH failed AS (
            SELECT provider_batch_id, purpose, model, requests, submitted_at
            FROM ai_batches b
            WHERE requests > 0 AND failed_count = requests
              AND submitted_at > now() - make_interval(secs => %(window)s)
              AND NOT EXISTS (
                SELECT 1 FROM ai_batches later
                WHERE later.purpose = b.purpose AND later.submitted_at > b.submitted_at
                  AND later.requests > 0 AND later.failed_count < later.requests
                  AND later.status IN ('completed', 'failed', 'expired', 'cancelled'))
        )
        SELECT purpose, model, COUNT(*) AS batches, SUM(requests) AS requests,
               MAX(EXTRACT(epoch FROM now() - submitted_at)) AS oldest_secs,
               (SELECT e.error FROM ai_batch_errors e
                WHERE e.provider_batch_id IN (SELECT provider_batch_id FROM failed f2
                                              WHERE f2.purpose = f.purpose)
                GROUP BY e.error ORDER BY COUNT(*) DESC LIMIT 1) AS reason
        FROM failed f
        GROUP BY purpose, model
        """,
        {"window": window},
    ):
        reason = f" The provider said: {r['reason']}" if r["reason"] else ""
        found.append(
            {
                "kind": "batch_failed_whole",
                "subject": r["purpose"],
                "severity": "critical",
                "message": (
                    f"{r['batches']} {r['purpose']} batch(es) on {r['model']} came back with "
                    f"every one of their {r['requests']} requests failed. A batch fails whole, "
                    "so this is the submission being rejected rather than bad inputs. The task "
                    "finishes 'done' with no error and no cost, so nothing else reports it."
                    f"{reason}"
                ),
                "detail": {
                    "purpose": r["purpose"],
                    "model": r["model"],
                    "batches": r["batches"],
                    "requests": r["requests"],
                    "oldest_hours": round((r["oldest_secs"] or 0) / 3600, 1),
                    "reason": r["reason"],
                },
            }
        )
    return found


def _detect_sources() -> list[dict[str, Any]]:
    """The per-source comparisons: ATS text share, first-check verdict rates,
    extraction failures concentrated on one host, postings left unread for
    want of the browser, and the batch failures that close clean.

    A section rather than code inline in detect(), because inline is what it
    was and inline meant unprotected. The loop in detect() wrapped the four
    extracted detectors; these ran ahead of it, so one of them raising took the
    whole hourly run down and every open alert auto-resolved with nothing left
    to re-observe it. That is the exact failure the loop was added for on
    2026-09-04, and it never covered these.
    """
    from core.batch import completion_window_seconds

    window = completion_window_seconds()
    resolvers = _bypassed_resolvers()
    return [
        *resolvers,
        *_ats_text_collapses({r["subject"] for r in resolvers}),
        *_verdict_rate_spikes(),
        *_failing_extractions(),
        *_unread_without_browser(),
        *_invalid_oauth_tokens(),
        *_parked_batches(),
        *_whole_failed_batches(window),
    ]
