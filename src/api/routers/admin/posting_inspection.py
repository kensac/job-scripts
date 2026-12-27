"""Admin posting rollups, call responses, and timeline inspection."""

from __future__ import annotations

import datetime
from typing import Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel

from api import db, page_refresh, sorting
from api import params as params_
from api.board import column_filters as column_filters_
from api.config_keys.fetching import FETCH_GIVE_UP_AFTER_FAILURES
from api.config_keys.health import ADMIN_STATS_CACHE_SECONDS
from api.connections import (
    MAX_FIRST,
    Keyset,
    PageInfo,
    SortKey,
    SortStack,
    decode_cursor,
    page_of,
    position_of,
)
from api.identity import AuthedUser
from api.posting_path import assembly as path_assembly
from api.posting_path.models import PostingPath
from api.problem import refuse
from api.routers.admin.query_ledger import QueryRecord, query_records
from api.routers.admin.shared import DIAGNOSTICS, count_of, require_admin
from api.stale_cache import Stale, StaleByKey
from core import catalog
from core.verdicts import reads

router = APIRouter(tags=[DIAGNOSTICS])


# Every url the ledger has checked, for the unfiltered page's total: a
# distinct count over both arms of ledger_rows, ~40 s on production under load
# (2026-10-13), and it moves by a few hundred an hour.
_CHECKED_URLS_COUNT = "SELECT COUNT(DISTINCT url) AS c FROM ledger_rows WHERE url IS NOT NULL"
_checked_urls = Stale(
    lambda: count_of(_CHECKED_URLS_COUNT),
    ADMIN_STATS_CACHE_SECONDS.read,
)

# A posting's verdict is the roll-up of its checks: one rejection anywhere
# makes it rejected, and passed is a pass with no rejection. page_fetches
# rows are only ever passed or failed (its CHECK constraint), so a rejection
# lives in ai_queries alone. These are the list's HAVING clauses, read for
# one url at a time (u.url) instead of grouping the whole ledger.
_REJECTED = "EXISTS (SELECT 1 FROM ai_queries q WHERE q.url = u.url AND q.status = 'rejected')"
_PASSED = """(EXISTS (SELECT 1 FROM ai_queries q WHERE q.url = u.url AND q.status = 'passed')
    OR EXISTS (SELECT 1 FROM page_fetches f WHERE f.url = u.url AND f.status = 'passed'
               AND f.method <> 'verification'))"""
_VERDICT_HOLDS = {"rejected": _REJECTED, "passed": f"NOT {_REJECTED} AND {_PASSED}"}
# The same verdicts as HAVING clauses, for the list grouped over every row.
_VERDICT_HAVING = {
    "rejected": "HAVING SUM(CASE WHEN status='rejected' THEN 1 ELSE 0 END) > 0",
    "passed": (
        "HAVING SUM(CASE WHEN status='rejected' THEN 1 ELSE 0 END) = 0 "
        "AND SUM(CASE WHEN status='passed' THEN 1 ELSE 0 END) > 0"
    ),
}

# Postings with neither verdict: every check failed or has no status. They
# are few (5,870 of 1,279,002 on 2026-11-01), found from the rows that are
# neither.
_NO_VERDICT_COUNT = f"""
    SELECT COUNT(*) AS c FROM (
        SELECT url FROM ai_queries
        WHERE url IS NOT NULL
          AND status IS DISTINCT FROM 'passed' AND status IS DISTINCT FROM 'rejected'
        UNION
        SELECT url FROM page_fetches
        WHERE status = 'failed' AND url IS NOT NULL AND method <> 'verification'
    ) u
    WHERE NOT {_REJECTED} AND NOT {_PASSED}
"""
_REJECTED_COUNT = (
    "SELECT COUNT(DISTINCT url) AS c FROM ai_queries WHERE status = 'rejected' AND url IS NOT NULL"
)


def _verdict_total(verdict: str) -> int:
    """Rejected is counted. Passed is every checked url less the rejected and
    the ones with no verdict: counting it directly took 3 to 4.5 min on
    production, against 11.6 s and 17 s for the two it subtracts, and the
    three add up exactly (1,279,002 = 517,274 + 755,858 + 5,870 on
    2026-11-01). Each count is read here, in one call, so they agree."""
    rejected = count_of(_REJECTED_COUNT)
    if verdict == "rejected":
        return rejected
    return count_of(_CHECKED_URLS_COUNT) - rejected - count_of(_NO_VERDICT_COUNT)


# The Passed and Rejected tabs' totals, lifetime counts like _checked_urls.
# Through the list's HAVING the rejected count alone took 66 s on production
# (2026-11-01), so the tab answered 503 before its page query started.
_verdict_totals: StaleByKey[str, int] = StaleByKey(ADMIN_STATS_CACHE_SECONDS.read)


def warm() -> None:
    """Start computing the list's lifetime totals, all checked urls and each
    verdict tab's, in the background (api.app, at startup)."""
    _checked_urls.warm()
    for verdict in _VERDICT_HOLDS:
        _verdict_totals.warm(verdict, lambda verdict=verdict: _verdict_total(verdict))


# Sortable columns of the rolled-up posting: key -> (expression over the
# rollup's columns, its type for the cursor, whether it can be NULL). Values
# are looked up here, never interpolated from the request, which is what
# keeps the ORDER BY safe. Company and title are MAX() over the checks, NULL
# when no check named one; the counts and the newest check never are.
_POSTING_SORTS = {
    "last_seen": ("last_seen", "timestamptz", False),
    "company": ("lower(company)", "text", True),
    "job_title": ("lower(job_title)", "text", True),
    "checks": ("checks", "bigint", False),
    "passed": ("passed", "bigint", False),
    "rejected": ("rejected", "bigint", False),
    "failed": ("failed", "bigint", False),
    "total_tokens": ("total_tokens", "numeric", False),
    "url": ("url", "text", False),
}


class CheckedPosting(BaseModel):
    """Every check ever run against one url, rolled up. The company and title
    are MAX() over the rows rather than a join to the catalog: this is the
    verdict ledger's own account of a posting, and it answers for urls the
    catalog no longer holds.

    `verdict` is the roll-up of the roll-up: one rejection anywhere makes the
    posting rejected, since a posting that fails any check is out. A posting
    with no verdict whose page fetch has failed fetch_give_up_after_failures
    times running is `unfetchable` rather than `other`: nothing automatic
    will fetch it again until an admin re-check succeeds.

    `content_failures` is the run of empty fetches since the last success,
    which is what the backoff and the give-up read; `failed` counts every
    failed row of any check, ever.
    """

    url: str
    company: str | None
    job_title: str | None
    config_name: str | None
    checks: int
    passed: int
    rejected: int
    failed: int
    total_tokens: int
    last_seen: datetime.datetime
    verdict: str
    content_failures: int
    unfetchable: bool


class CheckedPostings(BaseModel):
    """A connection (api.connections) over the checked postings, in the
    order of the sort stack and then url."""

    nodes: list[CheckedPosting]
    page_info: PageInfo
    total_count: int
    sort: str
    dir: str
    sorts: list[dict[str, str]]
    sortable: list[str]


_POSTING_TOTALS = """
    MAX(company) AS company,
    MAX(job_title) AS job_title,
    MAX(config_name) AS config_name,
    COUNT(*) AS checks,
    SUM(CASE WHEN status='passed' THEN 1 ELSE 0 END) AS passed,
    SUM(CASE WHEN status='rejected' THEN 1 ELSE 0 END) AS rejected,
    SUM(CASE WHEN status='failed' THEN 1 ELSE 0 END) AS failed,
    COALESCE(SUM(total_tokens), 0) AS total_tokens,
    MAX(created_at) AS last_seen
"""


# The newest postings, as urls in order. Rows newest first are cheap (each arm
# walks its created_at index), so read a window of them, keep each url's first
# appearance, and widen the window until the page is full or the ledger runs
# out. Keeping a row only when it is its url's newest made each candidate a
# correlated lookup, run on all 955k fetches before the sort: 2.5 min and more
# on production (2026-10-13). The two arms of ledger_rows are read from their
# tables: through the view, while its fetch arm was planned sealed, this was a
# sort of every fetch (4.3 s) rather than a walk of its index.
#
# The order is a url's newest check, then url, as the grouped read orders
# last_seen descending. After a cursor at (time, url), each arm reads the
# rows past it; a url found there whose newest check is not past the cursor
# (a later check, or one at the cursor's time with a url not after its url)
# was ordered before the cursor, and is dropped.
_NEWEST_ROWS = """
    (SELECT url, created_at FROM ai_queries WHERE url IS NOT NULL {after}
     ORDER BY created_at DESC LIMIT %(n)s)
    UNION ALL
    (SELECT url, created_at FROM page_fetches
     WHERE url IS NOT NULL AND method <> 'verification' {after}
     ORDER BY created_at DESC LIMIT %(n)s)
    ORDER BY created_at DESC, url LIMIT %(n)s
"""
_PAST_CURSOR = (
    "AND created_at <= %(seen)s::timestamptz "
    "AND (created_at < %(seen)s::timestamptz OR url > %(url)s)"
)
_SEEN_SINCE = """
    SELECT u.url FROM unnest(%(urls)s::text[]) AS u(url)
    WHERE EXISTS (SELECT 1 FROM ai_queries q
                  WHERE q.url = u.url AND (q.created_at > %(seen)s::timestamptz
                    OR (q.created_at = %(seen)s::timestamptz AND u.url <= %(url)s)))
       OR EXISTS (SELECT 1 FROM page_fetches f
                  WHERE f.url = u.url AND f.method <> 'verification'
                    AND (f.created_at > %(seen)s::timestamptz
                      OR (f.created_at = %(seen)s::timestamptz AND u.url <= %(url)s)))
"""


def _newest_urls(after: list | None, count: int, verdict: str | None = None) -> list[str]:
    """Up to `count` urls by newest check, after the cursor position
    (newest check, url). With a verdict, a url is kept only when it holds
    that verdict, checked against its whole history; the window widens until
    the page is full."""
    window = max(count * 4, 200)
    params: dict = {}
    past = ""
    if after is not None:
        params = {"seen": after[0], "url": after[1]}
        past = _PAST_CURSOR
    checked: set[str] = set()
    kept: set[str] = set()
    while True:
        rows = db.query(_NEWEST_ROWS.format(after=past), {**params, "n": window})
        whole = rows
        if len(rows) == window:
            # An arm cuts a run of equal times wherever its scan stops, so the
            # oldest time read may lack urls that sort before the ones it has.
            # A full window is at least as new as either arm's cut, so every
            # newer time is whole; the oldest waits for a wider window.
            whole = [r for r in rows if r["created_at"] > rows[-1]["created_at"]]
        urls = list(dict.fromkeys(r["url"] for r in whole))
        # A wider window repeats the narrower one; each url is checked once.
        unchecked = [url for url in urls if url not in checked]
        if unchecked:
            passing = set(unchecked)
            if after is not None:
                passing -= {r["url"] for r in db.query(_SEEN_SINCE, {**params, "urls": unchecked})}
            if verdict is not None:
                passing = {
                    r["url"]
                    for r in db.query(
                        "SELECT u.url FROM unnest(%(urls)s::text[]) AS u(url) "
                        f"WHERE {_VERDICT_HOLDS[verdict]}",
                        {"urls": sorted(passing)},
                    )
                }
            kept.update(passing)
            checked.update(unchecked)
        urls = [url for url in urls if url in kept]
        if len(urls) >= count or len(rows) < window:
            return urls[:count]
        window *= 4


_RECENT_POSTINGS = f"""
    SELECT selected.url, totals.*, streak.failures AS content_failures
    FROM unnest(%(urls)s::text[]) WITH ORDINALITY AS selected(url, position)
    CROSS JOIN LATERAL (
        SELECT {_POSTING_TOTALS} FROM ledger_rows WHERE url = selected.url
    ) totals
    CROSS JOIN LATERAL ({page_refresh.FETCH_STREAK.format(url="selected.url")}) streak
    ORDER BY selected.position
"""


_URL_STREAK = page_refresh.FETCH_STREAK.format(url="ledger_rows.url")


def _checked_posting(row: dict, give_up: int) -> CheckedPosting:
    unfetchable = row["content_failures"] >= give_up
    if row["rejected"] > 0:
        verdict = "rejected"
    elif row["passed"] > 0:
        verdict = "passed"
    elif unfetchable:
        verdict = "unfetchable"
    else:
        verdict = "other"
    return CheckedPosting(**row, verdict=verdict, unfetchable=unfetchable)


@router.get("/jobs")
def list_jobs(
    first: int = Query(ge=1, le=MAX_FIRST),
    after: str | None = None,
    q: str | None = None,
    config: str | None = None,
    verdict: str | None = None,
    sources: str | None = None,
    sort: str = "last_seen",
    dir: str = "desc",
    user: AuthedUser = Depends(require_admin),
) -> CheckedPostings:
    ledger_filters = ["url IS NOT NULL"]
    params: dict = {}
    wanted_sources = params_.csv(sources)
    if wanted_sources:
        # Same shape as _query_filter_clause(): ai_queries is keyed by url and source lives on
        # the job, so a subquery keeps this composable with the count and page
        # queries below rather than making every other filter ambiguous.
        ledger_filters.append("url IN (SELECT url FROM jobs WHERE source = ANY(%(sources)s))")
        params["sources"] = wanted_sources
    if q:
        ledger_filters.append(
            "(url LIKE %(q)s OR company LIKE %(q)s OR job_title LIKE %(q)s OR reason LIKE %(q)s)"
        )
        params["q"] = db.contains_pattern(q)
    if config:
        ledger_filters.append("config_name = %(config)s")
        params["config"] = config
    having = _VERDICT_HAVING.get(verdict or "", "")
    # The count below wraps this, and the planner drops a subquery output
    # nobody reads, so the streak is paid for only on the page.
    rollup = f"""
        SELECT url, {_POSTING_TOTALS},
            (SELECT streak.failures FROM ({_URL_STREAK}) streak) AS content_failures
        FROM ledger_rows
        WHERE url IN (SELECT url FROM ledger_rows WHERE {" AND ".join(ledger_filters)})
        GROUP BY url
        {having}
    """
    sorts = sorting.parse(sort, dir, _POSTING_SORTS, "last_seen")
    query = {
        "q": q or "",
        "config": config or "",
        "verdict": verdict or "",
        "sources": wanted_sources,
        "sorts": sorts,
    }
    position = decode_cursor(after, query) if after else None
    # url is unique per row, so it ends every order; sorted by url already,
    # it is not repeated.
    keys = [
        SortKey(
            _POSTING_SORTS[s["key"]][0],
            _POSTING_SORTS[s["key"]][1],
            s["dir"] == "desc",
            _POSTING_SORTS[s["key"]][2],
        )
        for s in sorts
    ]
    if sorts[-1]["key"] != "url":
        keys.append(SortKey("url", "text", descending=False, nullable=False))
    order = SortStack(tuple(keys))
    if len(ledger_filters) == 1 and sorts == [{"key": "last_seen", "dir": "desc"}]:
        # Walk the time index to find the page, then read history only for
        # those URLs. created_at is NOT NULL, so DESC has the same ordering
        # as DESC NULLS LAST and can use the existing index backwards.
        # Every check still contributes to that URL's reported totals.
        verdict_tab = verdict if verdict in _VERDICT_HOLDS else None
        total = (
            _checked_urls.get()
            if verdict_tab is None
            else _verdict_totals.get(verdict_tab, lambda: _verdict_total(verdict_tab))
        )
        order.after(position, {})  # refuses a cursor of the wrong shape
        urls = _newest_urls(position, first + 1, verdict_tab)
        rows = db.query(_RECENT_POSTINGS, {"urls": urls}) if urls else []
        sort_values = [[r["last_seen"], r["url"]] for r in rows]
    else:
        total = count_of(f"SELECT COUNT(*) AS c FROM ({rollup}) sub", params)
        page_params = {**params, "limit": first + 1}
        after_clause = order.after(position, page_params)
        # Each node's position is read as the order computes it, so a
        # cursor cannot disagree with the database's lower().
        sort_columns = ", ".join(f"{k.expression} AS sort_{i}" for i, k in enumerate(keys))
        rows = db.query(
            f"SELECT posting.*, {sort_columns} FROM ({rollup}) posting WHERE {after_clause} "
            f"ORDER BY {order.order_by()} LIMIT %(limit)s",
            page_params,
        )
        sort_values = [[r.pop(f"sort_{i}") for i in range(len(keys))] for r in rows]
    positions = {
        r["url"]: order.position(values) for r, values in zip(rows, sort_values, strict=True)
    }
    nodes, page_info = page_of(rows, first, query, lambda r: positions[r["url"]])
    give_up = FETCH_GIVE_UP_AFTER_FAILURES.read()
    return CheckedPostings(
        nodes=[_checked_posting(r, give_up) for r in nodes],
        page_info=page_info,
        total_count=total,
        # Echoed so the UI can render the active sort without duplicating the
        # default, and sortable so it never has to guess the accepted keys.
        sort=sorts[0]["key"],
        dir=sorts[0]["dir"],
        sorts=sorts,
        sortable=sorted(_POSTING_SORTS),
    )


# Catalog order: sort key -> (expression, its type for the cursor, whether it
# can be NULL). `added_at` is the id: ids are handed out as postings are first
# seen, so the order is the same and the primary key serves it on 1.1M rows.
_CATALOG_SORTS = {
    "added_at": ("j.id", "bigint", False),
    "date_posted": ("j.date_posted", "timestamptz", True),
    "company": ("lower(j.company)", "text", True),
    "title": ("lower(j.title)", "text", True),
    "source": ("j.source", "text", True),
}


class CatalogPosting(BaseModel):
    """One catalog posting, whether or not any check has run on it. `closed` is
    what the latest page verification shows: 'open', 'closed', or null when
    nothing has looked. `on_board` is set only when the read
    names a person, and is that person's materialized board."""

    job_id: int
    url: str
    company: str | None
    title: str | None
    source: str | None
    locations: list[str]
    date_posted: datetime.datetime | None
    added_at: datetime.datetime
    available: bool
    closed: str | None
    on_board: bool | None


class CatalogPostings(BaseModel):
    """A connection (api.connections). `total_count` is null unless asked for
    with `with_total`, because an exact count over the catalog takes over a
    second."""

    nodes: list[CatalogPosting]
    page_info: PageInfo
    total_count: int | None
    column_filters: list[column_filters_.ColumnFilter]
    filter_fields: list[column_filters_.FilterField]
    sorts: list[dict[str, str]]
    sortable: list[str]


@router.get("/jobs/catalog")
def list_catalog_jobs(
    first: int = Query(ge=1, le=MAX_FIRST),
    after: str | None = None,
    q: str | None = None,
    sources: str | None = None,
    column_filters: str | None = Query(default=None, max_length=12000),
    board_user: int | None = None,
    on_board: bool | None = None,
    sort: Literal["added_at", "date_posted", "company", "title", "source"] = "added_at",
    dir: Literal["asc", "desc"] = "desc",
    with_total: bool = False,
    user: AuthedUser = Depends(require_admin),
) -> CatalogPostings:
    """Every posting in the catalog, checked or not, under the board's typed
    column filters. `/jobs` is the verdict ledger's view and never shows a
    posting nothing has checked; this is the catalog's."""
    rules, extra, params = column_filters_.compile_filters(column_filters, catalog_only=True)
    params.update({"limit": first + 1, "board_user": board_user})
    wanted_sources = params_.csv(sources)
    query = {
        "q": q or "",
        "sources": wanted_sources,
        "column_filters": [r.model_dump(mode="json") for r in rules],
        "board_user": board_user,
        "on_board": on_board,
        "sort": sort,
        "dir": dir,
    }
    position = decode_cursor(after, query) if after else None
    if q:
        extra.append("AND (j.company ILIKE %(q)s OR j.title ILIKE %(q)s OR j.url ILIKE %(q)s)")
        params["q"] = db.contains_pattern(q)
    if wanted_sources:
        extra.append("AND j.source = ANY(%(sources)s)")
        params["sources"] = wanted_sources
    if on_board is not None:
        if board_user is None:
            raise refuse(422, "BOARD_USER_REQUIRED", "on_board needs board_user")
        extra.append(
            f"AND {'' if on_board else 'NOT '}EXISTS (SELECT 1 FROM board_visible bv "
            "WHERE bv.user_id = %(board_user)s AND bv.job_id = j.id)"
        )
    expression, expression_type, nullable = _CATALOG_SORTS[sort]
    order = Keyset(
        sort=expression,
        sort_type=expression_type,
        tie="j.id",
        tie_type="bigint",
        descending=dir == "desc",
        nullable=nullable,
    )
    where = "\n".join(extra)
    # job_comp is joined only for a pay filter. The planner removes an unused
    # LEFT JOIN but still keeps j.url, so the unfiltered count read the 256 MB
    # url index instead of the 23 MB company index: 0.72-0.83 s against
    # 0.23 s warm on 1.48M rows (production, 2026-11-01).
    tables = "jobs j" + (
        " LEFT JOIN job_comp pay ON pay.url = j.url" if column_filters_.reads_pay(rules) else ""
    )
    count_params = dict(params)
    after_clause = order.after(position, params)
    rows = db.query(
        f"""
        SELECT j.id AS job_id, j.url, j.company, j.title, j.source,
               COALESCE(j.locations, '{{}}') AS locations, j.date_posted,
               j.created_at AS added_at, {catalog.IS_AVAILABLE.format(job="j")} AS available,
               {reads.closed_verdict("j.url")} AS closed,
               CASE WHEN %(board_user)s::int IS NULL THEN NULL
                    ELSE EXISTS (SELECT 1 FROM board_visible bv
                                 WHERE bv.user_id = %(board_user)s AND bv.job_id = j.id) END
                 AS on_board,
               {expression} AS sort_value
        FROM {tables}
        WHERE TRUE {where} AND {after_clause}
        ORDER BY {order.order_by()}
        LIMIT %(limit)s
        """,
        params,
    )
    nodes, page_info = page_of(
        rows, first, query, lambda r: position_of(r["sort_value"], r["job_id"])
    )
    total = None
    if with_total:
        # Exact count, 0.23 s warm unfiltered on 1.48M rows (2026-11-01); opt-in for that reason.
        total = count_of(f"SELECT COUNT(*) AS c FROM {tables} WHERE TRUE {where}", count_params)
    return CatalogPostings(
        nodes=[CatalogPosting(**r) for r in nodes],
        page_info=page_info,
        total_count=total,
        column_filters=rules,
        filter_fields=column_filters_.fields(catalog_only=True),
        sorts=[{"key": sort, "dir": dir}],
        sortable=sorted(_CATALOG_SORTS),
    )


class QueryResponses(BaseModel):
    """Every model call against one url, whole rows, oldest first. This is the
    drawer that shows what was asked and what came back, so it carries the
    prompt and the page text the list deliberately leaves out."""

    rows: list[QueryRecord]


@router.get("/jobs/responses")
def job_responses(url: str, user: AuthedUser = Depends(require_admin)) -> QueryResponses:
    return QueryResponses(rows=query_records("url = %s ORDER BY id ASC", (url,)))


class TimelineEntry(BaseModel):
    """One check in a posting's history, thin enough to render as a line. The
    interesting column is `reason`: a posting's story is the sequence of
    verdicts and why each one was given."""

    id: int
    created_at: datetime.datetime
    config_name: str | None
    check_type: str | None
    status: str | None
    reason: str | None
    model: str | None
    total_tokens: int | None
    duration_ms: int | None
    error: str | None


class PostingTimeline(BaseModel):
    """`content_failures` and `unfetchable` mean what they do on the list."""

    rows: list[TimelineEntry]
    content_failures: int
    unfetchable: bool


@router.get("/jobs/timeline")
def job_timeline(url: str, user: AuthedUser = Depends(require_admin)) -> PostingTimeline:
    failures = page_refresh.fetch_failure_streaks([url]).get(url, 0)
    return PostingTimeline(
        content_failures=failures,
        unfetchable=failures >= FETCH_GIVE_UP_AFTER_FAILURES.read(),
        rows=db.query_as(
            TimelineEntry,
            "SELECT id, created_at, config_name, check_type, status, reason, model, "
            "total_tokens, duration_ms, error "
            "FROM ledger_rows WHERE url = %s ORDER BY id ASC",
            (url,),
        ),
    )


@router.get("/jobs/path")
def job_path(
    url: str, board_user: int | None = None, user: AuthedUser = Depends(require_admin)
) -> PostingPath:
    """Every published board's and every enabled filter's path for one posting,
    or, with `board_user`, that person's filters and personal board: the view
    they get, including why the posting is or is not on their board."""
    if board_user is not None:
        row = db.query_one("SELECT id FROM jobs WHERE url = %s", (url,))
        path = path_assembly.for_user(row["id"], board_user) if row else None
    else:
        path = path_assembly.for_admin(url)
    if path is None:
        raise refuse(404, "NOT_FOUND", "unknown job")
    return path
