"""Live checks and the verdict rows they write, and the page fetch they read.

run_check is THE single way any worker or API path runs a live AI check and
records its verdict, and Verdict.row the one shape every verdict row takes,
batched or live. Every row carries the full column set (company, title,
model, duration, tokens, context) so audit surfaces never show gaps, and
metrics are incremented in exactly one place (Verdict.count). Do not call
add_ai_result directly from new code paths; route them through here.

The second half is the fetch a check reads: refresh_page re-reads a posting,
from its board's own API where one answers and with a browser otherwise, and
fetch_parked_sql is the backoff that keeps automatic paths off a page whose
fetches keep coming back empty.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, TypeVar

from pydantic import BaseModel

from api import ai_pause, db, fetching, hosts, metrics, model_calls, telemetry
from api.ai import live_calls
from api.budget.booking import Booking, book_live
from api.budget.cap import SpendCapReached
from api.config_keys.fetching import (
    FETCH_ENGINE,
    FETCH_GIVE_UP_AFTER_FAILURES,
    FETCH_HOST_LIMITS,
    FETCH_RETRY_AFTER_HOURS,
    FETCH_RETRY_MAX_HOURS,
    STATIC_FETCH_MIN_CHARS,
)
from api.model_choice import AIConfig
from core import catalog, env, page_fetches, pricing
from core import providers as core_providers
from core.fetching.ats import resolvers
from core.fetching.ats.common import Status, source_posting_url
from core.fetching.ats.eightfold import EIGHTFOLD
from core.fetching.ats.google import GOOGLE
from core.fetching.ats.resolvers import listing_prefixes
from core.fetching.hosts import hostname, pace_key
from core.store import Page, add_ai_result, add_ai_results, ai_result_row

logger = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)


async def run_check[T: BaseModel](
    cfg: AIConfig,
    *,
    url: str,
    check_type: str,
    instructions: str,
    input_text: str,
    response_model: type[T],
    verdict_of: Callable[[T], tuple[bool, str | None]],
    booking: Booking,
    page_fetch_id: int | None,
    company: str = "",
    job_title: str = "",
    filter_name: str | None = None,
    prompt_hash: str | None = None,
    context: str = "worker",
) -> tuple[T | None, dict[str, int | None]]:
    """Runs one structured check, records a complete verdict row + metrics.

    verdict_of maps the parsed response to (rejected, reason). Failures are
    recorded (status 'failed') and re-raised for the caller's retry policy.

    The call is booked here, to `booking`, in the transaction that writes its
    verdict, so the verdict names it (model_call_id); a caller does not book
    it again. page_fetch_id is the fetch whose text input_text was built from.
    """
    common: dict[str, Any] = dict(
        url=url,
        check_type=check_type,
        model=cfg.model,
        provider=cfg.provider,
        key_source=cfg.key_source,
        reasoning_effort=cfg.params.get("reasoning_effort") or cfg.params.get("effort"),
        filter_name=filter_name,
        prompt_hash=prompt_hash,
        company=company,
        job_title=job_title,
        instructions=instructions,
        page_fetch_id=page_fetch_id,
        context=context,
        # live_calls.parse already emits transport metrics for a live call.
        record_call_metrics=False,
    )

    def record(usage: dict[str, int | None], **outcome: Any) -> None:
        duration_ms = int((time.monotonic() - start) * 1000)
        with db.transaction():
            call_id = book_live(booking, cfg.model, usage, duration_ms)
            record_ai_verdict(Verdict(usage=usage, model_call_id=call_id, **common, **outcome))

    start = time.monotonic()
    try:
        parsed, usage = await live_calls.parse(cfg, instructions, input_text, response_model)
    except ai_pause.AIPaused, SpendCapReached:
        # Refused before any request: nothing was asked, so there is no
        # verdict to record, failed or otherwise.
        raise
    except Exception as exc:
        record(
            exc.usage if isinstance(exc, model_calls.PaidParseError) else {},
            rejected=None,
            reason=f"{check_type} check failed: {str(exc)[:100]}",
            parsed_json=None,
            error=str(exc),
        )
        telemetry.capture(
            "ai_call_failed",
            properties={
                "provider": cfg.provider,
                "model": cfg.model,
                "purpose": check_type,
                "context": context,
                "error_class": type(exc).__name__,
                "error": str(exc)[:500],
                "url": url,
            },
        )
        raise
    rejected, reason = (
        verdict_of(parsed) if parsed is not None else (None, "AI returned no parsed response")
    )
    record(
        usage,
        rejected=rejected,
        reason=reason,
        parsed_json=json.dumps(parsed.model_dump()) if parsed is not None else None,
    )
    return parsed, usage


_ZERO_USAGE = dict.fromkeys(
    (
        "prompt_tokens",
        "completion_tokens",
        "total_tokens",
        "cached_tokens",
        "cache_write_tokens",
        "reasoning_tokens",
    ),
    0,
)


@dataclass(frozen=True, kw_only=True)
class Verdict:
    """The shared result shape. A missing decision is a failed attempt.

    Live calls already emit provider metrics inside live_calls.parse; batch callers
    emit them here. Both paths keep consumed tokens on failed attempts.
    """

    url: str
    check_type: str
    rejected: bool | None
    reason: str | None
    parsed_json: str | None
    usage: dict[str, int | None]
    model: str | None
    # None takes the provider that declares `model`. A batch result names only
    # its model, and a fixed default labelled every Anthropic batch verdict's
    # metrics as OpenAI's.
    provider: str | None = None
    key_source: str = "owner"
    company: str = ""
    job_title: str = ""
    instructions: str | None = ""
    filter_name: str | None = None
    prompt_hash: str | None = None
    context: str = "worker"
    batched: bool = False
    batch_id: str | None = None
    reasoning_effort: str | None = None
    error: str | None = None
    record_call_metrics: bool = True
    shared_call: bool = False
    request_sha256: str | None = None
    page_fetch_id: int | None = None
    # A live call's ledger row; a batched verdict finds its own on insert
    # (core.store).
    model_call_id: int | None = None

    def __post_init__(self) -> None:
        if self.provider is None:
            object.__setattr__(
                self, "provider", core_providers.provider_of(self.model) or "unknown"
            )
        if self.shared_call:
            if self.usage:
                raise ValueError("a companion verdict cannot carry its own provider usage")
            # The caller already booked this response on another verdict. Explicit
            # zero allocation is different from an absent provider usage receipt.
            object.__setattr__(self, "usage", dict(_ZERO_USAGE))
            object.__setattr__(self, "record_call_metrics", False)

    @property
    def status(self) -> str:
        """The verdict row's status: failed when no decision was reached."""
        return "failed" if self.rejected is None else "rejected" if self.rejected else "passed"

    def row(self) -> dict[str, Any]:
        """The ai_queries row this verdict writes."""
        return ai_result_row(
            self.url,
            self.status,
            self.reason,
            self.check_type,
            model=self.model,
            filter_name=self.filter_name,
            prompt_hash=self.prompt_hash,
            company=self.company,
            job_title=self.job_title,
            instructions=self.instructions,
            parsed_json=self.parsed_json,
            config_name=self.context,
            batch_id=self.batch_id,
            reasoning_effort=self.reasoning_effort,
            error=self.error,
            request_sha256=self.request_sha256,
            page_fetch_id=self.page_fetch_id,
            model_call_id=self.model_call_id,
        )

    def count(self) -> None:
        """Process metrics, which a rolled-back transaction cannot take back."""
        metrics.CHECKS.labels(self.check_type, self.status).inc()
        if not self.record_call_metrics:
            return
        usage = self.usage
        metrics.AI_CALLS.labels(
            self.provider, self.model or "unknown", "error" if self.rejected is None else "ok"
        ).inc()
        if not usage:
            return
        cost = pricing.estimate_cost_usd(
            self.model,
            usage.get("prompt_tokens"),
            usage.get("completion_tokens"),
            cached_tokens=usage.get("cached_tokens"),
            cache_write_tokens=usage.get("cache_write_tokens"),
            batched=self.batched,
        )
        if cost is not None:
            metrics.AI_COST_USD.labels(self.provider, self.model or "unknown", self.key_source).inc(
                float(cost)
            )


def record_ai_verdict(verdict: Verdict) -> int:
    """Write one verdict row and count it in the process metrics; the row's
    id."""
    with db.transaction():
        (query_id,) = add_ai_results([verdict.row()])
    verdict.count()
    return query_id


def record_ai_verdicts(verdicts: list[Verdict]) -> list[int]:
    """record_ai_verdict for many, in one round trip, without metrics.

    The caller counts each verdict after its own transaction commits.
    """
    return add_ai_results([verdict.row() for verdict in verdicts])


def host_paced(url: str) -> bool:
    """True when this url's host has used its hourly fetch allowance.

    app_config fetch_host_limits maps a host to page fetches per hour,
    fleet-wide; a host absent from it is not paced. The allowance is counted
    from the content rows the fleet wrote for that host in the last hour,
    passed or failed, so every worker reads the same ledger and no worker
    needs to know about the others. A host that blocks bursts (www.tesla.com
    served 12 pages in an hour on 2026-09-03 and then blocked 19 of the next
    32) is drip-fed at the rate it tolerates instead of being pulled off.
    """
    limits = FETCH_HOST_LIMITS.read()
    host = hostname(url)
    per_hour = limits.get(host)
    if not per_hour:
        return False
    # A fetch that stopped short of the browser may have sent the host
    # nothing (an Eightfold page skips the static tier), and at most one
    # cheap request, so it is not spent from the browser's allowance.
    row = db.query_one(
        "SELECT COUNT(*) AS n FROM page_fetches WHERE created_at > now() - interval '1 hour' "
        "AND (url LIKE %(https)s OR url LIKE %(http)s) "
        "AND method IS DISTINCT FROM %(needs_browser)s",
        {
            "https": f"https://{host}/%",
            "http": f"http://{host}/%",
            "needs_browser": page_fetches.NEEDS_BROWSER,
        },
    )
    used = row["n"] if row else 0
    if used >= per_hour:
        logger.info(f"{host}: {used} of {per_hour} fetches this hour used; deferring {url}")
        telemetry.capture(
            "fetch_deferred",
            properties={"fetch_host": host, "per_hour": per_hour, "used": used, "url": url},
        )
        return True
    return False


# The method of the failed fetch of a Google careers posting whose own data
# the resolver could not read (refresh_page): its page is never fetched.
GOOGLE_UNREAD = "posting data unread"


# The run of fetches that brought back no posting text since the url's last
# one that did. The failed content rows refresh_content writes are the only
# memory of an attempt, so the run is read off them rather than kept as state
# that could disagree. A passed fetch whose text is not the posting's
# (page_text_rejections: a maintenance notice, a career site's shell) brought
# back none either: counting it is what parks a posting whose site only ever
# serves that page, or whose text the rule rejects wrongly, instead of
# fetching it again every window.
# A fetch that stopped short of the browser on a host without one
# (page_fetches.NEEDS_BROWSER) is in the run but is not a failure of the page:
# `failures` and `last_failed` leave it out, and are what a host with the
# browser waits on and what gives up on a posting; `misses` and `last_missed`
# keep it, and are what a host without the browser waits on, so it does not
# ask the cheap tiers again every cycle. Either way a posting the browser was
# never asked for is waited on, never abandoned, and a host that can read it
# is not held off by the hosts that cannot.
# It walks each arm's url index, a few dozen rows a url at most.
FETCH_STREAK = f"""
    SELECT count(*) FILTER (WHERE f.method IS DISTINCT FROM '{page_fetches.NEEDS_BROWSER}')
               AS failures,
           max(f.created_at) FILTER (WHERE f.method IS DISTINCT FROM
                                     '{page_fetches.NEEDS_BROWSER}') AS last_failed,
           count(*) AS misses, max(f.created_at) AS last_missed
    FROM page_fetches f
    WHERE f.url = {{url}}
      AND (f.status = 'failed'
           OR EXISTS (SELECT 1 FROM page_text_rejections r WHERE r.fetch_id = f.id))
      AND f.id > COALESCE((SELECT max(p.id) FROM page_fetches p
                           WHERE p.url = {{url}} AND p.status = 'passed'
                             AND NOT EXISTS (SELECT 1 FROM page_text_rejections r
                                             WHERE r.fetch_id = p.id)), 0)
"""


def fetch_parked_sql(url: str) -> str:
    """A predicate, true when no automatic path on this host may fetch the
    page at `url` (a SQL expression): it is inside the wait after its latest
    empty fetch, which doubles with each consecutive one up to
    fetch_retry_max_hours, or it has failed fetch_give_up_after_failures
    times running and is unfetchable. A fetch that stopped short of the
    browser never counts toward giving up, and counts toward the wait only on
    a host without the browser (FETCH_STREAK).
    A manual re-check calls refresh_content without asking, and one success
    ends the run. Thresholds are read on every call, so a change on the
    config page applies on the next cycle; they are validated positive ints,
    which is what makes formatting them in safe."""
    base = FETCH_RETRY_AFTER_HOURS.read()
    cap = FETCH_RETRY_MAX_HOURS.read()
    give_up = FETCH_GIVE_UP_AFTER_FAILURES.read()
    run, last = ("failures", "last_failed") if env.BROWSER_FETCH else ("misses", "last_missed")
    return f"""EXISTS (
        SELECT 1 FROM ({FETCH_STREAK.format(url=url)}) streak
        WHERE streak.failures >= {give_up}
           OR streak.{last} > now() - interval '1 hour'
                * LEAST({base} * power(2, streak.{run} - 1), {cap}))"""


def fetch_parked_urls(urls: list[str]) -> set[str]:
    """The urls fetch_parked_sql keeps every automatic path away from."""
    if not urls:
        return set()
    rows = db.query(
        f"SELECT u AS url FROM unnest(%s::text[]) u WHERE {fetch_parked_sql('u')}", (urls,)
    )
    return {r["url"] for r in rows}


def fetch_failure_streaks(urls: list[str]) -> dict[str, int]:
    """Consecutive empty fetches since the last success that count toward
    giving up, for urls with any."""
    if not urls:
        return {}
    rows = db.query(
        f"SELECT u AS url, s.failures FROM unnest(%s::text[]) u "
        f"CROSS JOIN LATERAL ({FETCH_STREAK.format(url='u')}) s WHERE s.failures > 0",
        (urls,),
    )
    return {r["url"]: r["failures"] for r in rows}


async def _page(fetch_id: int, text: str) -> Page:
    """A page the fetcher read, marked not the posting's own when its writer
    judged it so (core.page_fetches.foreign): the maintenance notice, a
    shell. ATS text is the board's own record and never is."""
    foreign = await asyncio.to_thread(page_fetches.rejected, [fetch_id])
    return Page(fetch_id, text, own=fetch_id not in foreign)


async def refresh_content(
    url: str,
    company: str = "",
    job_title: str = "",
    context: str = "manual",
    scrape_sem: asyncio.Semaphore | None = None,
    on_deferred: Callable[[], None] | None = None,
) -> tuple[str | None, str | None]:
    """refresh_page, for a caller that keeps no answer pointing at the fetch
    and wants the posting's text: None when the page that came back is not
    the posting's own (Page.own), as when nothing came back."""
    page, closure = await refresh_page(
        url, company, job_title, context, scrape_sem, on_deferred=on_deferred
    )
    return (page.text if page and page.own else None), closure


async def refresh_page(
    url: str,
    company: str = "",
    job_title: str = "",
    context: str = "manual",
    scrape_sem: asyncio.Semaphore | None = None,
    on_deferred: Callable[[], None] | None = None,
) -> tuple[Page | None, str | None]:
    """Re-fetches a posting and returns fresh text, or None when the posting is
    gone.

    Every request to a board host takes this address's slot for it
    (api.hosts.take_read), from the budget the pulls take theirs from, and
    an open slot goes to a pull waiting on the host first. A read that gets
    no slot does not ask the host: it returns (None, None), writes nothing,
    and calls `on_deferred`, so the next pass tries again, as a read the
    fetch_host_limits allowance defers does. A 'recheck' that reuses cached text can only ever re-run the model
    over the page as it looked before it closed. It cannot discover a closure,
    which is the one thing a recheck is usually asked to do.

    Returns (page, closure_signal): the text and the fetch that stored it.
    closure_signal is 'ats_gone' and only that: it is set when the BOARD
    ITSELF reports the posting deleted, which is a fact rather than an
    inference. A redirect is explicitly not a closure: the page comes back
    and the closed-check judges it.

    scrape_sem, when given, is held ONLY around the browser fetch. ATS
    resolution is cheap and is the common path, so gating it on the scrape
    budget would throttle the fast case behind the slow one."""
    ats_url, listings_url = _board_read_target(url)
    if not await _read_slot(ats_url, on_deferred):
        return None, None
    ats_res = await (
        asyncio.to_thread(resolvers.resolve_listed, url, listings_url)
        if listings_url
        else asyncio.to_thread(resolvers.resolve, ats_url)
    )
    if ats_res.status is Status.REFUSED:
        # Too many from this address: the browser would ask the same host
        # again. The host's gap widens for the listing pulls too, and the
        # read is deferred like host_paced below.
        await asyncio.to_thread(hosts.refused, pace_key(ats_url))
        return None, None
    if ats_res.status is Status.GONE:
        record_manual(
            url=url,
            check_type="closed",
            rejected=True,
            reason="ATS reports posting gone",
            company=company,
            job_title=job_title,
            context=context,
        )
        return None, "ats_gone"
    if ats_res.ok and ats_res.text and not fetching.looks_blocked(ats_res.text):
        # The host answered this address, which ends a refusal streak as an
        # accepted pull does: posting reads are the only requests to a host
        # while its pulls are held off, so without this an address the host
        # answers could stay held until a probe pull was claimed.
        await asyncio.to_thread(hosts.succeeded, pace_key(ats_url))
        fetch_id = await asyncio.to_thread(
            page_fetches.record, url, "passed", "ats text", ats_res.text
        )
        if ats_res.posted:
            catalog.fill_date_posted(url, ats_res.posted)
        return Page(fetch_id, ats_res.text), None

    if GOOGLE.matches(url):
        # Google's careers page is the site, its navigation and a search
        # sidebar of other openings, whether read with a browser or without
        # (ats.google.GoogleCareers), so it is never fetched as the posting's text:
        # 626 such fetches of 280 postings were stored before the resolver
        # read the posting's own data. One the resolver could not read is a
        # failed fetch, which waits and gives up like any other
        # (fetch_parked_sql), and the posting keeps the feed's text.
        await asyncio.to_thread(page_fetches.record, url, "failed", GOOGLE_UNREAD)
        return None, None
    if host_paced(url):
        # Deferred, not failed: no row is written, so the next cycle tries
        # again once the host's hour has room. Writing 'failed' here would
        # park the posting (fetch_parked_sql) and count toward giving up on
        # it, for a host that only asked to be fed slowly.
        if on_deferred is not None:
            on_deferred()
        return None, None
    # The page itself, when it is on another host than the board's reader,
    # takes that host's slot too.
    if pace_key(url) != pace_key(ats_url) and not await _read_slot(url, on_deferred):
        return None, None
    return await _fetch_page_itself(url, listings_url, context, scrape_sem), None


async def _read_slot(url: str, on_deferred: Callable[[], None] | None) -> bool:
    """Whether this address may ask `url`'s host now (api.hosts.take_read);
    `on_deferred` is called when it may not."""
    if await asyncio.to_thread(hosts.take_read, pace_key(url)) is None:
        return True
    metrics.SCRAPES.labels("host_held").inc()
    if on_deferred is not None:
        on_deferred()
    return False


def _board_read_target(url: str) -> tuple[str, str | None]:
    """(the url the board resolver reads, the listing url of a site known
    only by a source that lists it on this host, else None)."""
    if "gh_jid=" in url:
        source = db.query_one(
            "SELECT s.listings_url FROM jobs j JOIN sources s ON s.name = j.source "
            "WHERE j.url = %s",
            (url,),
        )
        return source_posting_url(url, source["listings_url"] if source else None), None
    if prefixes := listing_prefixes(url):
        # An Eightfold or Phenom site is known by a source listing it on this
        # host, never by the posting URL's shape: a guessed endpoint on a host
        # that is not theirs would answer 404 and read as a closure.
        source = db.query_one(
            "SELECT listings_url FROM sources "
            "WHERE starts_with(listings_url, %s) OR starts_with(listings_url, %s) "
            "ORDER BY name LIMIT 1",
            prefixes,
        )
        return url, source["listings_url"] if source else None
    return url, None


async def _fetch_page_itself(
    url: str,
    listings_url: str | None,
    context: str,
    scrape_sem: asyncio.Semaphore | None,
) -> Page | None:
    """Fetch the posting's own page, without a browser where the engine
    config allows and the browser otherwise; None, with a failed fetch
    recorded, when nothing came back."""
    # The browserless tier, when the engine config asks for it or this host
    # has no browser: a fetch with a real Chrome fingerprint, accepted only
    # when the page plainly came back whole (api.fetching.fetch_static).
    # Anything short of that goes to the browser below, so the tier can save
    # a browser fetch but never replace one with a shell. The row says
    # 'static', so the share each engine serves is readable from the content
    # rows. An Eightfold or Phenom page fetched without a browser is a shell
    # that clears the gate (see ats.eightfold, ats.phenom), so a posting
    # whose resolver did not answer goes straight to the browser.
    shell_without_browser = listings_url is not None or EIGHTFOLD.serves_shell(url)
    if not shell_without_browser and (
        not env.BROWSER_FETCH or FETCH_ENGINE.read() == "static_first"
    ):
        static = await fetching.fetch_static(url, STATIC_FETCH_MIN_CHARS.read())
        if static:
            fetch_id = await asyncio.to_thread(page_fetches.record, url, "passed", "static", static)
            return await _page(fetch_id, static)
    if not env.BROWSER_FETCH:
        # Stopped where the browser would have started, and said so: the row
        # parks the posting like an empty fetch (fetch_parked_sql), so the
        # cheap tiers are not asked again every cycle, but never counts
        # toward giving up on it, because the page was not read the one way
        # that might work. A worker with the browser, or this one once it is
        # turned on, reads it at the next try.
        metrics.SCRAPES.labels("needs_browser").inc()
        await asyncio.to_thread(page_fetches.record, url, "failed", page_fetches.NEEDS_BROWSER)
        return None
    if scrape_sem is not None:
        async with scrape_sem:
            content, redirected = await fetching.fetch_page(url)
    else:
        content, redirected = await fetching.fetch_page(url)
    if content:
        # A redirect is not a verdict. Recording a closure here without the
        # page being read marked 74 live jobs dead: boards rewrite posting
        # URLs constantly and no URL comparison separates a canonicalisation
        # from a bounce. The browser followed the redirect and has the page,
        # so the closed-check reads it and decides. That costs an AI call on
        # redirecting postings and is worth it: the model can tell a posting
        # from a careers index, and a URL cannot.
        if redirected:
            logger.info(f"{url} landed elsewhere; letting the check judge the page")
        fetch_id = await asyncio.to_thread(page_fetches.record, url, "passed", "scraped", content)
        return await _page(fetch_id, content)
    # A fetch that came back with nothing (blocked, timed out, empty) is
    # recorded, because without a record every hourly ingest and every
    # backfill tried it again: fulltime had 52 such postings on 2026-09-04
    # and spent 20 minutes an hour on them, from every worker, which was also
    # most of the fleet's block rate. The row is the memory the callers key
    # off to wait before retrying, and the run of them decides how long and
    # whether to stop (fetch_parked_sql). No input_content, so nothing
    # downstream reads it as a page; extraction_failing counts it.
    page_fetches.record(url, "failed", "fetch returned nothing")
    telemetry.capture(
        "fetch_failed",
        properties={"url": url, "fetch_host": hostname(url), "context": context},
    )
    return None


def record_manual(
    *,
    url: str,
    check_type: str,
    rejected: bool,
    reason: str,
    company: str = "",
    job_title: str = "",
    context: str = "worker",
) -> None:
    """Record a verdict decided without an AI call (the board says the
    posting is gone, say): the same complete row shape, the same metrics."""
    status = "rejected" if rejected else "passed"
    add_ai_result(
        url,
        status,
        reason,
        check_type,
        company=company,
        job_title=job_title,
        config_name=context,
    )
    metrics.CHECKS.labels(check_type, status).inc()
