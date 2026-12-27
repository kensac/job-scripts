"""Administrative company name analytics route."""

from __future__ import annotations

from collections.abc import Callable
from typing import Literal, NamedTuple

from fastapi import APIRouter, Depends, Query

from api import db, rates, signals
from api import params as params_
from api.companies.models import (
    CompanyCoverage,
    CompanyDetail,
    CompanyList,
    ListedCompany,
    _CompanyRow,
    _Count,
    _CurrencyRow,
    _OpenRow,
    _RepostRow,
    _ResponseRow,
    _StatusRow,
)
from api.companies.projection import _bucket, _item
from api.companies.queries import (
    _BASE_SQL,
    _CAVEATS,
    _CURRENCY_SQL,
    _CUTS,
    _OPEN_SQL,
    _OUTCOME_KINDS,
    _REPOST_SQL,
    _RESPONSE_SQL,
    _STATUS_SQL,
)
from api.config_keys.health import ADMIN_STATS_CACHE_SECONDS
from api.connections import MAX_FIRST, decode_cursor, page_of
from api.identity import AuthedUser
from api.mail import pipeline as mail_pipeline
from api.problem import refuse
from api.routers.admin.shared import require_admin
from api.stale_cache import StaleByKey

router = APIRouter(prefix="/admin")

# Sort key -> the value of an aggregate row it orders by. None can be missing
# (applications_n is COALESCEd); the company key breaks ties.
_SORTABLE: dict[str, Callable[[_CompanyRow], str | int]] = {
    "company_name": lambda r: r.company_name.casefold(),
    "total_postings_seen": lambda r: r.total_postings_seen,
    "comp_extracted_n": lambda r: r.comp_found,
    "applications": lambda r: r.applications_n,
}


@router.get("/companies")
def list_companies(
    q: str | None = None,
    applied: bool = False,
    has_comp: bool = False,
    repost: bool = False,
    sort: Literal["company_name", "total_postings_seen", "comp_extracted_n", "applications"] = (
        "total_postings_seen"
    ),
    dir: Literal["asc", "desc"] = "desc",
    first: int = Query(ge=1, le=MAX_FIRST),
    after: str | None = None,
    min_sample: int = Query(default=rates.DEFAULT_MIN_SAMPLE, ge=1),
    user: AuthedUser = Depends(require_admin),
) -> CompanyList:
    """A connection (api.connections) over the company names, searched and
    sorted over the whole aggregate."""
    return _list_companies(
        q, applied, has_comp, repost, sort, dir, first, after, min_sample, user=user
    )


# The aggregate behind every page, per lens and admin. Grouping the catalog
# took 30 s on production (2026-10-13) and costs the same for one page as for
# every name, so it is computed once per lens and served stale for
# admin_stats_cache_seconds; a search and each page after the first are cut
# from it rather than regrouping the catalog for every scroll.
_aggregates: StaleByKey[tuple[bool, bool, bool, int], list[_CompanyRow]] = StaleByKey(
    ADMIN_STATS_CACHE_SECONDS.read
)


def _aggregate(applied: bool, has_comp: bool, repost: bool, user_id: int) -> list[_CompanyRow]:
    return db.query_as(
        _CompanyRow,
        _BASE_SQL.format(cuts=_CUTS),
        {
            "user_id": user_id,
            "applied": applied,
            "has_comp": has_comp,
            "repost": repost,
            "min_urls": signals.REPOST_MIN_URLS,
            "min_span": signals.REPOST_MIN_SPAN_DAYS,
        },
    )


class _CompanySupplements(NamedTuple):
    currency: dict[str, list[_CurrencyRow]]
    statuses: dict[str, list[_StatusRow]]
    open_rows: dict[str, _OpenRow]
    reposts: dict[str, _RepostRow]
    responses: dict[str, _ResponseRow]


def _fetch_company_supplements(keys: list[str], user_id: int) -> _CompanySupplements:
    if not keys:
        return _CompanySupplements({}, {}, {}, {}, {})
    currency = _bucket(db.query_as(_CurrencyRow, _CURRENCY_SQL, {"keys": keys}))
    statuses = _bucket(db.query_as(_StatusRow, _STATUS_SQL, {"keys": keys, "user_id": user_id}))
    open_rows = {r.company_key: r for r in db.query_as(_OpenRow, _OPEN_SQL, {"keys": keys})}
    reposts = {
        r.company_key: r
        for r in db.query_as(
            _RepostRow,
            _REPOST_SQL,
            {
                "keys": keys,
                "min_urls": signals.REPOST_MIN_URLS,
                "min_span": signals.REPOST_MIN_SPAN_DAYS,
            },
        )
    }
    responses = {
        r.company_key: r
        for r in db.query_as(
            _ResponseRow,
            _RESPONSE_SQL,
            {
                "keys": keys,
                "user_id": user_id,
                "outcomes": list(_OUTCOME_KINDS),
                "intermediaries": mail_pipeline.intermediary_domains(),
            },
        )
    }
    return _CompanySupplements(currency, statuses, open_rows, reposts, responses)


def _list_companies(
    q: str | None,
    applied: bool,
    has_comp: bool,
    repost: bool,
    sort: str,
    dir: str,
    first: int,
    after: str | None,
    min_sample: int,
    *,
    user: AuthedUser,
) -> CompanyList:
    needle = (q or "").strip().lower()
    query = {
        "q": needle,
        "applied": applied,
        "has_comp": has_comp,
        "repost": repost,
        "sort": sort,
        "dir": dir,
    }
    position = decode_cursor(after, query) if after else None
    # A cursor is unsigned, so its position is checked to be one this sort
    # writes: any other type cannot be compared with a row's.
    if position is not None and not (
        isinstance(position, list)
        and len(position) == 2
        and isinstance(position[0], str if sort == "company_name" else int)
        and isinstance(position[1], str)
    ):
        raise refuse(400, "INVALID_CURSOR", "the cursor is not from this query")
    named = [
        r
        for r in _aggregates.get(
            (applied, has_comp, repost, user.id),
            lambda: _aggregate(applied, has_comp, repost, user.id),
        )
        if needle in r.company_key
    ]
    total = len(named)
    # Sorted over the whole aggregate before the page is cut, not within the
    # slice: a page-local sort would reorder 50 rows and call it a ranking of
    # 7,564.
    value = _SORTABLE[sort]
    descending = dir == "desc"
    named.sort(key=lambda r: (value(r), r.company_key), reverse=descending)
    if position is not None:
        mark = (position[0], position[1])
        named = [
            r
            for r in named
            if (
                (value(r), r.company_key) < mark if descending else (value(r), r.company_key) > mark
            )
        ]
    rows, page_info = page_of(named[: first + 1], first, query, lambda r: [value(r), r.company_key])
    return CompanyList(
        nodes=[
            ListedCompany(
                company_key=row.company_key,
                company_name=row.company_name,
                total_postings_seen=row.total_postings_seen,
                comp_extracted_n=row.comp_found,
                applications=row.applications_n,
            )
            for row in rows
        ],
        page_info=page_info,
        coverage=_coverage(min_sample),
        total_count=total,
        caveats=_CAVEATS,
        filters=params_.applied(
            q=[needle] if needle else [],
            applied=["true"] if applied else [],
            has_comp=["true"] if has_comp else [],
            repost=["true"] if repost else [],
        ),
        filterable=["q", "applied", "has_comp", "repost"],
        sorts=[{"key": sort, "dir": dir}],
        sortable=sorted(_SORTABLE),
    )


def _coverage(min_sample: int) -> CompanyCoverage:
    awaiting = db.query_one_as(
        _Count,
        "SELECT count(*) AS c FROM email_messages m WHERE NOT EXISTS "
        "(SELECT 1 FROM email_events e WHERE e.message_id = m.id)",
    )
    return CompanyCoverage(
        messages_awaiting_classification=awaiting.c if awaiting else 0,
        min_sample=min_sample,
    )


@router.get("/company")
def company_detail(
    key: str,
    min_sample: int = Query(default=rates.DEFAULT_MIN_SAMPLE, ge=1),
    user: AuthedUser = Depends(require_admin),
) -> CompanyDetail:
    """One company name in full: pay ranges by currency, the calling admin's
    applications and the replies to them, how many postings still answer, and
    its largest re-listing. `key` is the list's `company_key`."""
    row = next(
        (
            r
            for r in _aggregates.get(
                (False, False, False, user.id), lambda: _aggregate(False, False, False, user.id)
            )
            if r.company_key == key
        ),
        None,
    )
    if row is None:
        raise refuse(404, "NOT_FOUND", "no postings carry that company name")
    supplements = _fetch_company_supplements([key], user.id)
    return CompanyDetail(
        company=_item(
            row,
            currency=supplements.currency.get(key, []),
            statuses=supplements.statuses.get(key, []),
            open_row=supplements.open_rows.get(key),
            repost=supplements.reposts.get(key),
            responses=supplements.responses.get(key),
            min_sample=min_sample,
        ),
        coverage=_coverage(min_sample),
    )
