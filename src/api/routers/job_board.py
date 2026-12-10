"""A person's board: the page of postings they see, and the vocabulary its
controls offer.

Membership comes from `api.board.visibility`; this router adds the person's
filters, column filters, sort and facet counts on top, and serves the status
vocabulary with what each status means.
"""

from __future__ import annotations

import datetime
from typing import Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from api import applications, db, sorting
from api import params as params_
from api.auth import require_user
from api.board import column_filters as column_filters_
from api.board import visibility
from api.board.ats import ATS_SQL, AtsName
from api.config import legacy_get_config
from api.identity import AuthedUser
from api.reports import ReportKind, report_kinds
from core import catalog, taste, verdict_reads
from core.derivations.compensation import CompBasis, CompPeriod
from core.verdict_reads import Openness

router = APIRouter()

# How a status ended, for a board that must not decide "is this over" or
# "which tone" by matching a name it hand-copied.
Outcome = Literal["won", "lost", "withdrawn"]

# Where a posting's own extraction got to. Written only by the upload handler
# and the extractors.
ExtractionStatus = Literal["pending", "done", "failed"]

_JOB_ROW = f"""
    j.id AS job_id, j.company, j.title, j.locations, j.terms, j.source,
    ({ATS_SQL}) AS ats,
    j.url, j.raw_url, {catalog.IS_AVAILABLE.format(job="j")} AS active, j.date_posted, j.created_at AS added_at,
    (SELECT p.status FROM posting_uploads p WHERE p.job_id = j.id) AS extraction_status,
    pay.comp_min, pay.comp_max, pay.comp_text, pay.comp_currency,
    pay.comp_period, pay.comp_basis,
    {verdict_reads.closed_verdict("j.url")} AS closed_verdict,
    uj.status, {applications.applied_on("uj")} AS date_applied, uj.notes, uj.size, uj.recruiter,
    uj.connection1, uj.connection2, uj.documents,
    COALESCE(uj.hidden, FALSE) AS hidden
"""


# Whitelisted server-side sort columns (all NULLS LAST so empty cells sink).
_SORTABLE = {
    "id": "j.id",
    "added_at": "j.created_at",
    "date_posted": "j.date_posted",
    "date_applied": applications.applied_on("uj"),
    "company": "lower(j.company)",
    "title": "lower(j.title)",
    "source": "j.source",
    "status": "uj.status",
    "comp": "pay.comp_max",
}

NOT_APPLIED = "not_applied"


def default_sort() -> list[dict[str, str]]:
    """How the board is ordered before anybody sorts it, from `app_config`.

    A configured key the board cannot sort by is dropped rather than passed to
    `sorting.clause`, which would look it up in `_SORTABLE` and raise on a read
    path. An admin editing this should get a board that ignores the typo, not
    one that 500s.
    """
    configured = legacy_get_config("board_default_sort") or []
    kept = [
        {"key": s["key"], "dir": "asc" if s.get("dir") == "asc" else "desc"}
        for s in configured
        if isinstance(s, dict) and s.get("key") in _SORTABLE
    ]
    return kept or [{"key": "added_at", "dir": "desc"}]


# Canonical status vocabulary, backend-owned. The column stays free text (the
# sheet import brought arbitrary values), so options are served as this canon
# unioned with whatever statuses actually exist on the user's rows.
DEFAULT_STATUSES = [
    "Application Submitted",
    "Follow-up",
    "Recruiter Screen",
    "Online Assessment",
    "Interview",
    "Final Round",
    "Offer",
    "Accepted",
    "Rejected",
    "No Longer Interested",
    taste.NOT_FOR_ME,
]

# (terminal, outcome) per status; see StatusMeta. The withdrawn pair mirrors
# api.mail.pipeline.events.WITHDRAWN_STATUSES.
_STATUS_META: dict[str, tuple[bool, Outcome | None]] = {
    "Accepted": (True, "won"),
    "Rejected": (True, "lost"),
    "No Longer Interested": (True, "withdrawn"),
    # Decided against before applying; the taste model's negative (core.taste).
    taste.NOT_FOR_ME: (True, "withdrawn"),
    "Withdrawn": (True, "withdrawn"),
}


class StatusMeta(BaseModel):
    """What a status MEANS, served beside the names so the board never decides
    "is this over" or "which tone" by matching a name it hand-copied. A status
    absent from the table is in play with no outcome."""

    name: str
    terminal: bool
    outcome: Outcome | None


class AtsCount(BaseModel):
    ats: AtsName
    count: int


class BoardOptions(BaseModel):
    """Everything the board's filter and edit controls need, generated from
    data instead of hardcoded in the client.

    `ats` here is the board-wide count, the profile of the board as a whole.
    The per-page counts under the other filters are `facets` on the list."""

    statuses: list[str]
    status_meta: list[StatusMeta]
    not_applied_sentinel: str
    sources: list[str]
    ats: list[AtsCount]
    report_kinds: list[ReportKind]


class BoardRow(BaseModel):
    """`_JOB_ROW`, in types: the posting, the ATS read off its url, and this
    person's own row over the top.

    `closed_verdict` is three-valued and must stay that way: 'open', 'closed',
    or null for never checked. `active` cannot answer this question, it is
    whatever a board's feed last said and nothing ever clears it."""

    job_id: int
    company: str | None
    title: str | None
    locations: list[str]
    terms: list[str]
    source: str
    ats: AtsName
    url: str
    raw_url: str | None
    active: bool
    date_posted: datetime.datetime | None
    added_at: datetime.datetime
    extraction_status: ExtractionStatus | None
    # float, not Decimal. psycopg hands back a Decimal and FastAPI's encoder
    # turned it into a number, which is what the board has always received and
    # what its type says. Declaring Decimal would make pydantic serialise it as
    # a STRING, silently, and the schema would agree with neither.
    comp_min: float | None
    comp_max: float | None
    comp_text: str | None
    comp_currency: str | None
    # Narrowed on measurement, not on the vocabulary alone: every comp_period
    # and comp_basis in production is one of these, so the type is the real
    # value set rather than a hope. `status` below is NOT narrowed, and that is
    # the same rule going the other way: it is free text by design.
    comp_period: CompPeriod | None
    comp_basis: CompBasis | None
    closed_verdict: Openness | None
    status: str | None
    date_applied: datetime.date | None
    notes: str | None
    size: str | None
    recruiter: str | None
    connection1: str | None
    connection2: str | None
    documents: str | None
    hidden: bool
    # A window count rides on the page when the caller asked for a total, so
    # one board read answers both. Excluded from the response: it is the same
    # number on every row and it is reported once, as `total`.
    total_rows: int | None = Field(default=None, exclude=True)


class Sort(BaseModel):
    key: str
    dir: str


FacetValue = column_filters_.FacetValue


class Facets(BaseModel):
    """Counts under every OTHER filter the page has on. Taken before the ats
    clause joins the rest, because a board-wide "rippling 4" beside a lens
    that holds none of them reads as a lie. `place` and `company` likewise
    leave out their own column conditions, so a pick never hides its siblings.

    A `place` value is a pick the place column filter takes: "remote", or
    "COUNTRY", "COUNTRY/REGION", "COUNTRY/REGION/CITY" (REGION may be empty)."""

    ats: list[AtsCount]
    place: list[FacetValue] = []
    company: list[FacetValue] = []


class Board(BaseModel):
    """One page of the board, and everything the page needs to render its own
    controls without re-deriving them."""

    rows: list[BoardRow]
    # Only the filters that narrowed anything, echoed back.
    filters: dict[str, list[str]]
    column_filters: list[column_filters_.ColumnFilter]
    filter_fields: list[column_filters_.FilterField]
    has_more: bool
    offset: int
    total: int | None
    facets: Facets | None
    # The active sort as applied, so the UI renders it without duplicating the
    # default, and the keys it may ask for.
    sorts: list[Sort]
    sortable: list[str]
    # When the board's membership was last computed, so a page can say "as of"
    # and a person knows a preference change has landed.
    board_computed_at: datetime.datetime | None


def status_meta(statuses: list[str]) -> list[StatusMeta]:
    metas = []
    for name in statuses:
        terminal, outcome = _STATUS_META.get(name, (False, None))
        metas.append(StatusMeta(name=name, terminal=terminal, outcome=outcome))
    return metas


def _ats_counts(filter_sql: str, params: dict) -> list[AtsCount]:
    """Rows per ATS on the person's board under `filter_sql`, most first."""
    return db.query_as(
        AtsCount,
        visibility.FAST.format(
            columns=f"({ATS_SQL}) AS ats, COUNT(*) AS count",
            extra=f"{filter_sql}\nGROUP BY 1 ORDER BY 2 DESC, 1",
        ),
        params,
    )


def _place_counts(filter_sql: str, params: dict) -> list[FacetValue]:
    """Rows per place on the board under `filter_sql`."""
    board = visibility.FAST.format(columns="j.id, j.locations", extra=filter_sql)
    return column_filters_.place_counts(board, params)


def _company_counts(filter_sql: str, params: dict) -> list[FacetValue]:
    board = visibility.FAST.format(columns="j.company", extra=filter_sql)
    return column_filters_.company_counts(board, params)


def _facets(
    rules: list[column_filters_.ColumnFilter], other: list[str], params: dict
) -> tuple[str, dict]:
    """`other` and every column condition except those on the facet's field,
    so the counts beside a pick are what adding a sibling would add."""
    clauses, column_params = column_filters_.compile_rules(rules, catalog_only=False)
    return "\n".join(clauses + other), {**params, **column_params}


@router.get("/user/jobs/options")
def job_options(user: AuthedUser = Depends(require_user)) -> BoardOptions:
    """Everything the board's filter/edit controls need, generated from data
    instead of hardcoded in the client."""
    in_use = [
        r["status"]
        for r in db.query(
            "SELECT DISTINCT status FROM user_jobs "
            "WHERE user_id = %s AND status IS NOT NULL AND status != '' ORDER BY status",
            (user.id,),
        )
    ]
    statuses = DEFAULT_STATUSES + [s for s in in_use if s not in DEFAULT_STATUSES]
    sources = [
        r["source"]
        for r in db.query(
            "SELECT source FROM user_source_set WHERE user_id = %s ORDER BY source",
            (user.id,),
        )
    ]
    # Counted, so the filter offers what is there rather than a fixed list.
    ats = _ats_counts("AND COALESCE(uj.hidden, FALSE) = FALSE", {"uid": user.id})
    return BoardOptions(
        statuses=statuses,
        status_meta=status_meta(statuses),
        not_applied_sentinel=NOT_APPLIED,
        sources=sources,
        ats=ats,
        report_kinds=report_kinds(),
    )


def _row_filters(
    *,
    include_hidden: bool,
    search: str | None,
    wanted_statuses: list[str],
    wanted_sources: list[str],
) -> tuple[list[str], dict]:
    """The clauses and parameters for the board's own filters (hidden rows,
    search, status, source); column filters and the ATS lens are separate."""
    clauses: list[str] = []
    params: dict = {}
    if not include_hidden:
        clauses.append("AND COALESCE(uj.hidden, FALSE) = FALSE")
    if search:
        clauses.append(
            "AND (j.company ILIKE %(search)s OR j.title ILIKE %(search)s OR j.url ILIKE %(search)s)"
        )
        params["search"] = db.contains_pattern(search)
    if wanted_statuses:
        named = [s for s in wanted_statuses if s != NOT_APPLIED]
        either = []
        if named:
            either.append("uj.status = ANY(%(statuses)s)")
            params["statuses"] = named
        if NOT_APPLIED in wanted_statuses:
            either.append("(uj.status IS NULL OR uj.status = '')")
        clauses.append(f"AND ({' OR '.join(either)})")
    if wanted_sources:
        clauses.append("AND j.source = ANY(%(sources)s)")
        params["sources"] = wanted_sources
    return clauses, params


def _board_facets(
    column_rules: list[column_filters_.ColumnFilter],
    column_clauses: list[str],
    row_clauses: list[str],
    params: dict,
) -> Facets:
    """Counts under every other filter on the page; see Facets. Taken before
    the ATS lens is added (2026-09-07)."""

    def without(field: str) -> tuple[str, dict]:
        return _facets([r for r in column_rules if r.field != field], row_clauses, params)

    return Facets(
        ats=_ats_counts("\n".join(column_clauses + row_clauses), params),
        place=_place_counts(*without("place")),
        company=_company_counts(*without("company")),
    )


def _board_total(rows: list[BoardRow], filter_sql: str, params: dict) -> int | None:
    """The filtered row count, from the window count the page carries."""
    if rows:
        return rows[0].total_rows
    # An offset past the end returns no row to carry the window count.
    row = db.query_one(visibility.FAST.format(columns="COUNT(*) AS c", extra=filter_sql), params)
    return row["c"] if row else 0


@router.get("/user/jobs")
def list_jobs(
    limit: int = 200,
    offset: int = 0,
    # Empty means "whatever the configured default is", so a caller that does
    # not care gets the same order the page opens on rather than a second
    # opinion baked into a signature.
    sort: str = "",
    dir: str = "desc",
    search: str | None = None,
    status: str | None = None,
    statuses: str | None = None,
    source: str | None = None,
    sources: str | None = None,
    ats: str | None = None,
    include_hidden: bool = False,
    with_total: bool = False,
    with_facets: bool = False,
    column_filters: str | None = Query(default=None, max_length=12000),
    user: AuthedUser = Depends(require_user),
) -> Board:
    limit = max(1, min(limit, 1000))
    offset = max(0, offset)
    sorts = sorting.parse(sort, dir, _SORTABLE, "added_at") if sort else default_sort()
    params: dict = {"uid": user.id, "limit": limit + 1, "offset": offset}
    column_rules, column_clauses, column_params = column_filters_.compile_filters(
        column_filters, catalog_only=False
    )
    params.update(column_params)
    wanted_statuses = params_.csv_with_scalar(statuses, status)
    wanted_sources = params_.csv_with_scalar(sources, source)
    wanted_ats = list(dict.fromkeys(value.lower() for value in params_.csv(ats)))
    row_clauses, row_params = _row_filters(
        include_hidden=include_hidden,
        search=search,
        wanted_statuses=wanted_statuses,
        wanted_sources=wanted_sources,
    )
    params.update(row_params)
    facets = (
        _board_facets(column_rules, column_clauses, row_clauses, params) if with_facets else None
    )
    extra = column_clauses + row_clauses
    if wanted_ats:
        extra.append(f"AND ({ATS_SQL}) = ANY(%(ats)s)")
        params["ats"] = wanted_ats

    filter_sql = "\n".join(extra)
    order = (
        f"ORDER BY {sorting.clause(sorts, _SORTABLE)}, j.id DESC LIMIT %(limit)s OFFSET %(offset)s"
    )
    # One pass, not two: the total rides on the page as a window count over
    # the same filtered set, so a sort with with_total costs one board read
    # rather than the count query and then the page query.
    columns = _JOB_ROW + (", COUNT(*) OVER () AS total_rows" if with_total else "")
    sql = visibility.FAST.format(columns=columns, extra=f"{filter_sql}\n{order}")
    rows = db.query_as(BoardRow, sql, params)
    total = _board_total(rows, filter_sql, params) if with_total else None
    has_more = len(rows) > limit
    rows = rows[:limit]
    return Board(
        rows=rows,
        filters=params_.applied(status=wanted_statuses, source=wanted_sources, ats=wanted_ats),
        column_filters=column_rules,
        filter_fields=column_filters_.fields(catalog_only=False),
        has_more=has_more,
        offset=offset,
        total=total,
        facets=facets,
        sorts=[Sort(**s) for s in sorts],
        sortable=sorted(_SORTABLE),
        board_computed_at=visibility.computed_at(user.id),
    )
