"""Administrative company name analytics route."""

from __future__ import annotations

from typing import Literal, NamedTuple

from fastapi import APIRouter, Depends, Query

from api import db, rates, signals
from api import params as params_
from api.auth import AuthedUser
from api.companies.models import (
    CompanyCoverage,
    CompanyList,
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
    _COUNT_SQL,
    _CURRENCY_SQL,
    _CUTS,
    _OPEN_SQL,
    _OUTCOME_KINDS,
    _REPOST_SQL,
    _RESPONSE_SQL,
    _STATUS_SQL,
)
from api.connections import MAX_FIRST, Keyset, decode_cursor, page_of, position_of
from api.mail import pipeline as mail_pipeline
from api.routers.admin import require_admin
from api.stale_cache import StaleByKey

router = APIRouter(prefix="/admin")

# Sort key -> the column of the named aggregate it orders by, and its type for
# the cursor. None of them can be NULL (applications_n is COALESCEd), so every
# order is a row comparison with the company key as its tie-break.
_SORTABLE = {
    "company_name": ("company_name", "text"),
    "total_postings_seen": ("total_postings_seen", "bigint"),
    "comp_extracted_n": ("comp_found", "bigint"),
    "applications": ("applications_n", "bigint"),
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
    """A connection (api.connections) over the company names, sorted over the
    whole aggregate. Served stale for admin_stats_cache_seconds per query and
    admin: the page groups the whole catalog and took 30 s on production
    (2026-10-13)."""
    args = (q, applied, has_comp, repost, sort, dir, first, after, min_sample)
    return _pages.get((*args, user.id), lambda: _list_companies(*args, user=user))


_pages: StaleByKey[tuple, CompanyList] = StaleByKey(
    lambda: int(db.get_config("admin_stats_cache_seconds"))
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


def _total_company_names(
    rows: list[_CompanyRow], past_start: bool, params: dict[str, object]
) -> int:
    if rows:
        return rows[0].total_names
    if past_start:
        total_row = db.query_one_as(_Count, _COUNT_SQL.format(cuts=_CUTS), params)
        return total_row.c if total_row else 0
    return 0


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
    pattern = f"%{q.strip().lower()}%" if q and q.strip() else None
    query = {
        "q": pattern or "",
        "applied": applied,
        "has_comp": has_comp,
        "repost": repost,
        "sort": sort,
        "dir": dir,
    }
    position = decode_cursor(after, query) if after else None
    column, column_type = _SORTABLE[sort]
    # Sorted over the whole aggregate before the page is cut, not within the
    # slice: a page-local sort would reorder 50 rows and call it a ranking of
    # 7,564.
    order = Keyset(
        sort=column,
        sort_type=column_type,
        tie="company_key",
        tie_type="text",
        descending=dir == "desc",
        nullable=False,
    )
    params: dict[str, object] = {
        "q": pattern,
        "limit": first + 1,
        "user_id": user.id,
        "applied": applied,
        "has_comp": has_comp,
        "repost": repost,
        "min_urls": signals.REPOST_MIN_URLS,
        "min_span": signals.REPOST_MIN_SPAN_DAYS,
    }
    after_clause = order.after(position, params)
    rows = db.query_as(
        _CompanyRow,
        _BASE_SQL.format(order=order.order_by(), cuts=_CUTS, after=after_clause),
        params,
    )
    sort_value = {
        "company_name": lambda r: r.company_name,
        "total_postings_seen": lambda r: r.total_postings_seen,
        "comp_extracted_n": lambda r: r.comp_found,
        "applications": lambda r: r.applications_n,
    }[sort]
    rows, page_info = page_of(
        rows, first, query, lambda r: position_of(sort_value(r), r.company_key)
    )
    supplements = _fetch_company_supplements([r.company_key for r in rows], user.id)
    total_names = _total_company_names(rows, position is not None, params)
    awaiting = db.query_one_as(
        _Count,
        "SELECT count(*) AS c FROM email_messages m WHERE NOT EXISTS "
        "(SELECT 1 FROM email_events e WHERE e.message_id = m.id)",
    )
    return CompanyList(
        nodes=[
            _item(
                row,
                currency=supplements.currency.get(row.company_key, []),
                statuses=supplements.statuses.get(row.company_key, []),
                open_row=supplements.open_rows.get(row.company_key),
                repost=supplements.reposts.get(row.company_key),
                responses=supplements.responses.get(row.company_key),
                min_sample=min_sample,
            )
            for row in rows
        ],
        page_info=page_info,
        coverage=CompanyCoverage(
            messages_awaiting_classification=awaiting.c if awaiting else 0,
            min_sample=min_sample,
        ),
        total_count=total_names,
        caveats=_CAVEATS,
        filters=params_.applied(
            q=[q.strip()] if q and pattern else [],
            applied=["true"] if applied else [],
            has_comp=["true"] if has_comp else [],
            repost=["true"] if repost else [],
        ),
        filterable=["q", "applied", "has_comp", "repost"],
        sorts=[{"key": sort, "dir": dir}],
        sortable=sorted(_SORTABLE),
    )
