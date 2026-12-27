"""Unauthenticated, allowlisted reads of published managed-board projections.

Serves the index of published lists, one list (cursor-paged, with the
viewer's filters and optional facet counts), and one posting with its fetched
text. The index and the list carry an ETag, so a returning viewer
revalidates to a 304 instead of downloading the page again.
"""

from __future__ import annotations

import base64
import datetime
import hashlib
import json
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Any, Literal, cast, get_args

from fastapi import APIRouter, Depends, Header, Query, Response
from pydantic import BaseModel

from api import clearance_check, db
from api.board import column_filters as column_filters_
from api.board.ats import ATS_SQL, AtsName
from api.config_keys.access import (
    PUBLIC_FEEDBACK_HOURLY_LIMIT,
    PUBLIC_JOB_LISTS_ENABLED,
    PUBLIC_LISTS_CREDIT,
    PUBLIC_LISTS_CREDIT_URL,
)
from api.params import csv
from api.problem import refuse
from api.reports import PublicReportKind, public_report_kinds
from core import catalog, page_fetches
from core.derivations.compensation import PayPeriodParam, canonical_compensation_period
from core.verdicts import reads
from core.verdicts.reads import Openness


def require_public_lists() -> None:
    """Refuse every public list route while the instance serves none
    (`public_job_lists_enabled`). The code tells a visitor's page that the
    instance publishes nothing, which an unknown slug's NOT_FOUND does not."""
    if not PUBLIC_JOB_LISTS_ENABLED.read():
        # Not cached, like the unknown-list refusals: turning lists on must
        # serve them at once.
        raise refuse(
            404,
            "PUBLIC_LISTS_OFF",
            "this instance does not publish job lists",
            headers={"Cache-Control": "no-store"},
        )


router = APIRouter(
    prefix="/public/job-lists",
    tags=["public-job-lists"],
    dependencies=[Depends(require_public_lists)],
)
PublicSort = Literal["posted", "added", "company", "title", "comp"]
_PUBLIC_SORTS: tuple[PublicSort, ...] = get_args(PublicSort)
SortDirection = Literal["asc", "desc"]
# What a posting says about visa sponsorship and about clearance, as its
# requirements reading (job_requirements, core.derivations.requirements)
# recorded it. "unstated" is a posting that says nothing, or one not read yet:
# that is not "not offered" and not "no clearance needed".
SponsorshipPick = Literal["offered", "unstated", "not_offered"]
ClearancePick = Literal["none", "unstated", "citizenship", "required"]
_SPONSORSHIP_VALUES: tuple[SponsorshipPick, ...] = ("offered", "unstated", "not_offered")
_CLEARANCE_VALUES: tuple[ClearancePick, ...] = ("none", "unstated", "citizenship", "required")
# One value per posting, so the counts of a facet add up to the list. A
# clearance level outranks citizenship, which a clearance implies; "none" is
# the posting saying outright that no clearance is required.
_REQUIREMENT_EXPRESSIONS: dict[str, str] = {
    "sponsorship": "COALESCE(req.sponsorship, 'unstated')",
    "clearance": (
        "CASE WHEN req.clearance <> 'none' THEN 'required' "
        "WHEN req.citizenship_required THEN 'citizenship' "
        "WHEN req.clearance = 'none' THEN 'none' ELSE 'unstated' END"
    ),
}
# Each value's condition on the reading itself, so that exactly one holds for
# any posting, with or without a reading (whose columns then read NULL). Kept
# beside _REQUIREMENT_EXPRESSIONS, which buckets the same way for the counts.
_REQUIREMENT_MATCHES: dict[str, dict[str, str]] = {
    "sponsorship": {
        "offered": "req.sponsorship = 'offered'",
        "not_offered": "req.sponsorship = 'not_offered'",
        "unstated": "req.sponsorship IS NULL",
    },
    "clearance": {
        "required": "req.clearance <> 'none'",
        "citizenship": "req.citizenship_required AND (req.clearance IS NULL OR req.clearance = 'none')",
        "none": "req.clearance = 'none' AND NOT req.citizenship_required",
        "unstated": "req.clearance IS NULL AND req.citizenship_required IS NOT TRUE",
    },
}
_REQUIREMENT_VALUES: dict[str, tuple[str, ...]] = {
    "sponsorship": _SPONSORSHIP_VALUES,
    "clearance": _CLEARANCE_VALUES,
}
# Every read of a list: the posting, its pay and its requirements reading.
# Both readings are url-keyed with at most one row, so neither multiplies rows.
_LIST_FROM = """managed_board_jobs mj JOIN jobs j ON j.id = mj.job_id
LEFT JOIN job_comp pay ON pay.url = j.url
LEFT JOIN job_requirements req ON req.url = j.url"""


class PublicJobListLink(BaseModel):
    slug: str
    name: str
    description: str
    job_count: int
    updated_at: datetime.datetime | None


class PublicListsCredit(BaseModel):
    """The instance's footer credit (`public_lists_credit` and its url), served
    with every public page so the page needs no request of its own for it."""

    text: str
    url: str


def _credit() -> PublicListsCredit | None:
    """None unless both halves are set: a credit with nowhere to lead, or an
    address with nothing to say, is not shown."""
    text = PUBLIC_LISTS_CREDIT.read()
    url = PUBLIC_LISTS_CREDIT_URL.read()
    return PublicListsCredit(text=text, url=url) if text and url else None


def _credit_part(credit: PublicListsCredit | None) -> str:
    """The credit's place in an ETag, so changing it is not answered with a 304."""
    return "" if credit is None else f"{credit.text}\0{credit.url}"


class PublicJobListIndex(BaseModel):
    job_lists: list[PublicJobListLink]
    credit: PublicListsCredit | None


class PublicCompensation(BaseModel):
    minimum: float | None
    maximum: float | None
    currency: str | None
    period: str | None
    basis: str | None
    text: str | None


class PublicJobCard(BaseModel):
    """No catalog source: which source a posting came from says how the
    catalog is built, which is the operator's business. `ats` stays, since
    where the apply link goes is the applicant's."""

    job_id: int
    company: str | None
    title: str | None
    locations: list[str]
    terms: list[str]
    ats: AtsName
    date_posted: datetime.datetime | None
    added_at: datetime.datetime
    active: bool
    closed_verdict: Openness | None
    compensation: PublicCompensation
    url: str


class PublicFacets(BaseModel):
    """Counts on the list under every other filter the viewer has on, so a
    pick never hides its siblings. A place value is a pick `place` takes.
    `sponsorship` and `clearance` carry every value, at 0 when none match, in
    the order a menu shows them."""

    place: list[column_filters_.FacetValue]
    company: list[column_filters_.FacetValue]
    terms: list[column_filters_.FacetValue]
    sponsorship: list[column_filters_.FacetValue]
    clearance: list[column_filters_.FacetValue]


class PublicJobList(BaseModel):
    """`accepts_feedback` is whether the list's feedback and report forms
    are open now: false while the administrator has intake switched off. Its
    presence is also what tells a page this API has them at all."""

    slug: str
    name: str
    description: str
    job_count: int
    matched_count: int
    updated_at: datetime.datetime | None
    jobs: list[PublicJobCard]
    next_cursor: str | None
    has_more: bool
    facets: PublicFacets | None = None
    accepts_feedback: bool
    credit: PublicListsCredit | None


class PublicJobDetail(BaseModel):
    """`report_kinds` is what the posting's report form offers, served so the
    page keeps no copy of the vocabulary."""

    job: PublicJobCard
    content: str | None
    content_fetched_at: datetime.datetime | None
    report_kinds: list[PublicReportKind]


@dataclass(frozen=True)
class _IndexRow:
    slug: str
    name: str
    description: str
    job_count: int
    updated_at: datetime.datetime | None
    public_revision: int


@dataclass(frozen=True)
class _BoardRow:
    id: int
    slug: str
    name: str
    description: str
    job_count: int
    updated_at: datetime.datetime | None
    public_revision: int


@dataclass(frozen=True)
class _JobRow:
    job_id: int
    sort_value: datetime.datetime | Decimal | str | None
    company: str | None
    title: str | None
    locations: list[str]
    terms: list[str]
    ats: AtsName
    date_posted: datetime.datetime | None
    added_at: datetime.datetime
    active: bool
    closed_verdict: Openness | None
    comp_min: Decimal | None
    comp_max: Decimal | None
    comp_currency: str | None
    comp_period: str | None
    comp_basis: str | None
    comp_text: str | None
    url: str


@dataclass(frozen=True)
class _DetailRow(_JobRow):
    content: str | None
    content_ref: dict[str, Any] | None
    content_fetched_at: datetime.datetime | None


_SORT_EXPRESSIONS: dict[PublicSort, str] = {
    "posted": "j.date_posted",
    "added": "j.created_at",
    "company": "lower(j.company)",
    "title": "lower(j.title)",
    "comp": "pay.comp_max",
}


def _etag(parts: list[str]) -> str:
    digest = hashlib.sha256("\n".join(parts).encode()).hexdigest()
    return f'"{digest}"'


_REVALIDATE = "public, max-age=0, must-revalidate"


def _not_modified(if_none_match: str | None, etag: str, response: Response) -> Response | None:
    """A 304 when the client already holds `etag`; otherwise None, with the
    ETag and cache headers set on `response`."""
    headers = {"ETag": etag, "Cache-Control": _REVALIDATE}
    # If-None-Match compares weakly (RFC 9110 13.1.2): a proxy that compresses
    # the response sends the ETag on as W/"...", and the browser sends that back.
    if etag in (tag.removeprefix("W/") for tag in csv(if_none_match)):
        return Response(status_code=304, headers=headers)
    response.headers.update(headers)
    return None


def _serialize_sort_value(value: datetime.datetime | Decimal | str | None) -> str | None:
    if isinstance(value, datetime.datetime):
        return value.isoformat()
    return str(value) if value is not None else None


def _encode_cursor(
    sort: PublicSort,
    direction: SortDirection,
    value: datetime.datetime | Decimal | str | None,
    job_id: int,
) -> str:
    payload = json.dumps(
        {"sort": sort, "dir": direction, "value": _serialize_sort_value(value), "job_id": job_id},
        separators=(",", ":"),
    ).encode()
    return base64.urlsafe_b64encode(payload).rstrip(b"=").decode()


def _decode_cursor(
    cursor: str, sort: PublicSort, direction: SortDirection
) -> tuple[datetime.datetime | Decimal | str | None, int]:
    try:
        payload = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4))
        parsed = json.loads(payload)
        if (
            set(parsed) != {"sort", "dir", "value", "job_id"}
            or parsed["sort"] != sort
            or parsed["dir"] != direction
            or not isinstance(parsed["job_id"], int)
            or parsed["job_id"] < 1
            or (parsed["value"] is not None and not isinstance(parsed["value"], str))
        ):
            raise ValueError
        raw_value: str | None = parsed["value"]
        value: datetime.datetime | Decimal | str | None = raw_value
        if raw_value is not None and sort in {"posted", "added"}:
            value = datetime.datetime.fromisoformat(raw_value)
            if value.tzinfo is None:
                raise ValueError
        elif raw_value is not None and sort == "comp":
            value = Decimal(raw_value)
        return value, parsed["job_id"]
    except (TypeError, ValueError, KeyError, InvalidOperation, json.JSONDecodeError) as exc:
        raise refuse(400, "INVALID_CURSOR", "invalid job list cursor") from exc


_INDEX_SQL = """
SELECT b.slug, b.name, b.description, count(mj.job_id)::int AS job_count,
       b.projection_updated_at AS updated_at, b.public_revision
FROM managed_boards b
LEFT JOIN managed_board_jobs mj ON mj.managed_board_id = b.id
WHERE b.published
GROUP BY b.id
ORDER BY b.slug
"""


@router.get("", response_model=PublicJobListIndex)
def list_public_job_lists(
    response: Response, if_none_match: str | None = Header(default=None)
) -> PublicJobListIndex | Response:
    rows = db.query_as(_IndexRow, _INDEX_SQL)
    credit = _credit()
    etag = _etag([f"{row.slug}:{row.public_revision}" for row in rows] + [_credit_part(credit)])
    unchanged = _not_modified(if_none_match, etag, response)
    if unchanged is not None:
        return unchanged
    return PublicJobListIndex(
        job_lists=[PublicJobListLink.model_validate(row, from_attributes=True) for row in rows],
        credit=credit,
    )


_BOARD_SQL = """
SELECT b.id, b.slug, b.name, b.description, count(mj.job_id)::int AS job_count,
       b.projection_updated_at AS updated_at, b.public_revision
FROM managed_boards b
LEFT JOIN managed_board_jobs mj ON mj.managed_board_id = b.id
WHERE b.slug = %s AND b.published
GROUP BY b.id
"""

_CARD_COLUMNS = f"""
mj.job_id, {{sort_expression}} AS sort_value, j.company, j.title, j.locations, j.terms,
({ATS_SQL}) AS ats, j.date_posted, j.created_at AS added_at,
{catalog.IS_AVAILABLE.format(job="j")} AS active,
{reads.closed_verdict("j.url")} AS closed_verdict,
pay.comp_min, pay.comp_max, pay.comp_currency, pay.comp_period, pay.comp_basis, pay.comp_text, j.url
"""


def _card(row: _JobRow) -> PublicJobCard:
    return PublicJobCard(
        job_id=row.job_id,
        company=row.company,
        title=row.title,
        locations=row.locations,
        terms=row.terms,
        ats=row.ats,
        date_posted=row.date_posted,
        added_at=row.added_at,
        active=row.active,
        closed_verdict=row.closed_verdict,
        compensation=PublicCompensation(
            minimum=float(row.comp_min) if row.comp_min is not None else None,
            maximum=float(row.comp_max) if row.comp_max is not None else None,
            currency=row.comp_currency,
            period=row.comp_period,
            basis=row.comp_basis,
            text=row.comp_text,
        ),
        url=row.url,
    )


def _cursor_predicate(
    expression: str, direction: SortDirection, value: datetime.datetime | Decimal | str | None
) -> str:
    comparator = ">" if direction == "asc" else "<"
    if value is None:
        return f"AND {expression} IS NULL AND mj.job_id {comparator} %(cursor_id)s"
    return f"AND ({expression} IS NULL OR {expression} {comparator} %(cursor_value)s OR ({expression} = %(cursor_value)s AND mj.job_id {comparator} %(cursor_id)s))"


@dataclass(frozen=True)
class _ListRequest:
    """Everything a viewer asked of one list: the page position, the free
    filters, and the picks from the counted menus."""

    limit: int
    cursor: str | None
    sort: PublicSort
    direction: SortDirection
    q: str | None
    wanted_terms: list[str]
    location: str | None
    remote: bool | None
    min_comp: Decimal | None
    comp_currency: str | None
    comp_period: PayPeriodParam | None
    hide_restricted: bool
    picks: list[column_filters_.ColumnFilter]
    # The requirement picks, by field: a posting matches any value picked.
    requirements: dict[str, list[str]]


@dataclass(frozen=True)
class _ListRead:
    """One consistent read of a list: the board, how many postings match, the
    page plus one row (the extra row says whether there is more), and the
    facet counts when asked for."""

    board: _BoardRow
    matched_count: int
    rows: list[_JobRow]
    facets: PublicFacets | None


def _viewer_filters(request: _ListRequest) -> tuple[list[str], dict[str, object]]:
    """The SQL clauses and parameters for the free filters a viewer chose."""
    filters: list[str] = []
    params: dict[str, object] = {}
    if request.q:
        filters.append("AND (j.company ILIKE %(q)s OR j.title ILIKE %(q)s OR j.url ILIKE %(q)s)")
        params["q"] = db.contains_pattern(request.q)
    if request.wanted_terms:
        filters.append("AND j.terms && %(terms)s")
        params["terms"] = request.wanted_terms
    if request.location:
        filters.append(
            "AND EXISTS (SELECT 1 FROM unnest(j.locations) AS loc WHERE loc ILIKE %(location)s)"
        )
        params["location"] = db.contains_pattern(request.location)
    if request.remote is not None:
        # Absence of classification is unknown, not evidence of an on-site role.
        filters.append(
            "AND EXISTS (SELECT 1 FROM locations l WHERE l.text = ANY(j.locations) AND l.remote = %(remote)s)"
        )
        params["remote"] = request.remote
    if request.min_comp is not None:
        filters.append(
            "AND COALESCE(pay.comp_max, pay.comp_min) >= %(min_comp)s AND pay.comp_currency = %(comp_currency)s AND pay.comp_period = %(comp_period)s"
        )
        params.update(
            min_comp=request.min_comp,
            comp_currency=request.comp_currency,
            comp_period=canonical_compensation_period(request.comp_period),
        )
    if request.hide_restricted and clearance_check.enabled():
        # A board may admit postings the clearance gate rejected (citizenship,
        # clearance, ITAR); a viewer can drop them. No verdict yet is not a rejection.
        # An instance that does not apply the check has no restriction to drop.
        filters.append(f"AND {reads.posting_status('j', 'clearance')} IS DISTINCT FROM 'rejected'")
    return filters, params


def _requirement_filters(request: _ListRequest, *, skip: str | None = None) -> list[str]:
    """The SQL clauses for the sponsorship and clearance picks, leaving out the
    field `skip` (whose own counts it must not narrow). Picks are validated
    against the vocabulary, so every clause is a fixed string."""
    clauses: list[str] = []
    for field, values in request.requirements.items():
        if not values or field == skip:
            continue
        # The OR of each picked value's own condition on the reading's columns,
        # rather than a test of the bucket expression: without "unstated", every
        # condition needs a reading, so the planner can start from the few
        # readings that match instead of walking the list to test each posting.
        matches = " OR ".join(f"({_REQUIREMENT_MATCHES[field][v]})" for v in values)
        clauses.append(f"AND ({matches})")
    return clauses


def _compile_column_filters(rules: list[column_filters_.ColumnFilter]) -> tuple[list[str], dict]:
    try:
        return column_filters_.compile_rules(rules, catalog_only=True)
    except ValueError as error:
        raise refuse(422, "INVALID_FILTER", str(error)) from error


def _public_facets(
    viewer_clauses: list[str], request: _ListRequest, params: dict[str, object]
) -> PublicFacets:
    def scope(field: str, columns: str) -> tuple[str, dict]:
        """The list under every filter except the picks on `field` itself."""
        clauses, extra = _compile_column_filters([r for r in request.picks if r.field != field])
        req_clauses = _requirement_filters(request, skip=field)
        return (
            f"SELECT {columns} FROM {_LIST_FROM} WHERE mj.managed_board_id = %(board_id)s "
            f"{' '.join(viewer_clauses + clauses + req_clauses)}",
            {**params, **extra},
        )

    def requirement_counts(field: str) -> list[column_filters_.FacetValue]:
        sql, sql_params = scope(field, f"{_REQUIREMENT_EXPRESSIONS[field]} AS value")
        counts = {
            row["value"]: row["n"]
            for row in db.query(
                f"SELECT value, COUNT(*) AS n FROM ({sql}) b GROUP BY 1", sql_params
            )
        }
        return [
            column_filters_.FacetValue(value=v, count=counts.get(v, 0))
            for v in _REQUIREMENT_VALUES[field]
        ]

    terms_sql, terms_params = scope("terms", "j.terms")
    return PublicFacets(
        sponsorship=requirement_counts("sponsorship"),
        clearance=requirement_counts("clearance"),
        place=column_filters_.place_counts(*scope("place", "j.id, j.locations")),
        company=column_filters_.company_counts(*scope("company", "j.company")),
        terms=db.query_as(
            column_filters_.FacetValue,
            f"SELECT t AS value, COUNT(*) AS count FROM ({terms_sql}) b, unnest(b.terms) t "
            "GROUP BY t ORDER BY 2 DESC, 1",
            terms_params,
        ),
    )


def _read_list(slug: str, request: _ListRequest, *, with_facets: bool) -> _ListRead:
    """Read the board, its matched count, one page and the facets in one
    repeatable-read snapshot, so the count and the page describe the same list."""
    expression = _SORT_EXPRESSIONS[request.sort]
    cursor_value, cursor_id = (
        _decode_cursor(request.cursor, request.sort, request.direction)
        if request.cursor
        else (None, None)
    )
    viewer_clauses, params = _viewer_filters(request)
    pick_clauses, pick_params = _compile_column_filters(request.picks)
    params.update(pick_params)
    params["fetch_limit"] = request.limit + 1
    # The matched count is under every filter; the page adds the cursor.
    matched_clauses = viewer_clauses + pick_clauses + _requirement_filters(request)
    page_clauses = list(matched_clauses)
    if request.cursor:
        page_clauses.append(_cursor_predicate(expression, request.direction, cursor_value))
        params.update(cursor_value=cursor_value, cursor_id=cursor_id)
    order = "ASC" if request.direction == "asc" else "DESC"
    jobs_sql = f"""
    SELECT {_CARD_COLUMNS.format(sort_expression=expression)}
    FROM {_LIST_FROM}
    JOIN managed_boards b ON b.id = mj.managed_board_id AND b.published
    WHERE mj.managed_board_id = %(board_id)s {" ".join(page_clauses)}
    ORDER BY {expression} {order} NULLS LAST, mj.job_id {order}
    LIMIT %(fetch_limit)s
    """
    with db.transaction():
        db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        board = db.query_one_as(_BoardRow, _BOARD_SQL, (slug,))
        if board is None:
            raise refuse(
                404, "NOT_FOUND", "unknown job list", headers={"Cache-Control": "no-store"}
            )
        params["board_id"] = board.id
        count = db.query_one(
            f"SELECT count(*) AS n FROM {_LIST_FROM} "
            f"WHERE mj.managed_board_id = %(board_id)s {' '.join(matched_clauses)}",
            params,
        )
        rows = db.query_as(_JobRow, jobs_sql, params)
        facets = _public_facets(viewer_clauses, request, params) if with_facets else None
    return _ListRead(
        board=board, matched_count=count["n"] if count else 0, rows=rows, facets=facets
    )


def _public_list_etag(
    request: _ListRequest,
    read: _ListRead,
    *,
    next_cursor: str | None,
    cards: list[PublicJobCard],
    accepts_feedback: bool,
    credit: PublicListsCredit | None,
) -> str:
    # Projection revisions identify membership, but posting facts and closure
    # evidence can change between projection runs. Hash the rendered page so a
    # revalidation cannot preserve stale public facts under an unchanged revision.
    return _etag(
        [
            read.board.slug,
            str(read.board.public_revision),
            request.cursor or "",
            str(request.limit),
            request.sort,
            request.direction,
            request.q or "",
            request.location or "",
            str(request.remote),
            str(request.min_comp),
            request.comp_currency or "",
            canonical_compensation_period(request.comp_period) or "",
            str(request.hide_restricted),
            str(read.matched_count),
            "\0".join(request.wanted_terms),
            next_cursor or "",
            *(rule.model_dump_json() for rule in request.picks),
            json.dumps(request.requirements, sort_keys=True),
            read.facets.model_dump_json() if read.facets else "",
            *(card.model_dump_json() for card in cards),
            str(accepts_feedback),
            _credit_part(credit),
        ]
    )


@router.get("/{slug}", response_model=PublicJobList)
def get_public_job_list(
    slug: str,
    response: Response,
    limit: int = Query(default=50, ge=1, le=100),
    cursor: str | None = None,
    # Declared as the orders the list offers, read as any string: a link
    # saved under an order it no longer offers opens in the default order
    # rather than refusing, the way an unknown sort key is treated elsewhere.
    sort: str = Query(
        default="posted",
        json_schema_extra={"enum": list(_PUBLIC_SORTS)},
        description="Anything outside the enum orders by posted.",
    ),
    dir: SortDirection = "desc",
    q: str | None = Query(default=None, max_length=200),
    terms: str | None = None,
    location: str | None = Query(default=None, max_length=200),
    remote: bool | None = None,
    min_comp: Decimal | None = Query(default=None, ge=0, le=100000000),
    comp_currency: str | None = Query(default=None, pattern="^[A-Z]{3}$"),
    comp_period: PayPeriodParam | None = None,
    hide_restricted: bool = False,
    place: list[str] = Query(default=[], max_length=50),
    not_place: list[str] = Query(default=[], max_length=50),
    company: list[str] = Query(default=[], max_length=50),
    not_company: list[str] = Query(default=[], max_length=50),
    sponsorship: list[SponsorshipPick] = Query(default=[]),
    clearance: list[ClearancePick] = Query(default=[]),
    with_facets: bool = False,
    if_none_match: str | None = Header(default=None),
) -> PublicJobList | Response:
    # Picks from the counted menus, the same conditions the tracker's place
    # and company filters compile (api.board.column_filters).
    picks = [
        column_filters_.ColumnFilter(field=field, operator=operator, value=json.dumps(values))
        for field, operator, values in (
            ("place", "any_of", place),
            ("place", "none_of", not_place),
            ("company", "any_of", company),
            ("company", "none_of", not_company),
        )
        if values
    ]
    if min_comp is not None and (comp_currency is None or comp_period is None):
        raise refuse(
            422, "COMP_UNITS_REQUIRED", "a compensation minimum requires currency and period"
        )
    order: PublicSort = cast(PublicSort, sort) if sort in _PUBLIC_SORTS else "posted"
    request = _ListRequest(
        limit=limit,
        cursor=cursor,
        sort=order,
        direction=dir,
        q=q,
        wanted_terms=csv(terms),
        location=location,
        remote=remote,
        min_comp=min_comp,
        comp_currency=comp_currency,
        comp_period=comp_period,
        hide_restricted=hide_restricted,
        picks=picks,
        # Sorted and deduplicated, so the same view has one ETag.
        requirements={
            "sponsorship": sorted(set(sponsorship)),
            "clearance": sorted(set(clearance)),
        },
    )
    read = _read_list(slug, request, with_facets=with_facets)
    page = read.rows[:limit]
    has_more = len(read.rows) > limit
    next_cursor = (
        _encode_cursor(order, dir, page[-1].sort_value, page[-1].job_id) if has_more else None
    )
    cards = [_card(row) for row in page]
    accepts_feedback = PUBLIC_FEEDBACK_HOURLY_LIMIT.read() > 0
    credit = _credit()
    etag = _public_list_etag(
        request,
        read,
        next_cursor=next_cursor,
        cards=cards,
        accepts_feedback=accepts_feedback,
        credit=credit,
    )
    unchanged = _not_modified(if_none_match, etag, response)
    if unchanged is not None:
        return unchanged
    board = read.board
    return PublicJobList(
        slug=board.slug,
        name=board.name,
        description=board.description,
        job_count=board.job_count,
        matched_count=read.matched_count,
        updated_at=board.updated_at,
        jobs=cards,
        next_cursor=next_cursor,
        has_more=has_more,
        facets=read.facets,
        accepts_feedback=accepts_feedback,
        credit=credit,
    )


@router.get("/{slug}/jobs/{job_id}", response_model=PublicJobDetail)
def get_public_job(slug: str, job_id: int, response: Response) -> PublicJobDetail:
    detail_sql = f"""
    SELECT {_CARD_COLUMNS.format(sort_expression="mj.sort_at")},
           content.input_content AS content, content.content_ref,
           content.created_at AS content_fetched_at
    FROM managed_board_jobs mj
    JOIN jobs j ON j.id = mj.job_id
    LEFT JOIN job_comp pay ON pay.url = j.url
    JOIN managed_boards b ON b.id = mj.managed_board_id AND b.published
    LEFT JOIN LATERAL (
        SELECT q.input_content, q.content_ref, q.created_at FROM page_texts q
        WHERE q.url = j.url
        ORDER BY q.id DESC LIMIT 1
    ) content ON TRUE
    WHERE b.slug = %s AND mj.job_id = %s
    """
    row = db.query_one_as(_DetailRow, detail_sql, (slug, job_id))
    if row is None:
        raise refuse(404, "NOT_FOUND", "unknown job", headers={"Cache-Control": "no-store"})
    response.headers["Cache-Control"] = _REVALIDATE
    [page] = page_fetches.resolve(
        [{"content": row.content, "ref": row.content_ref}], "content", "ref"
    )
    return PublicJobDetail(
        job=_card(row),
        content=page["content"],
        content_fetched_at=row.content_fetched_at,
        report_kinds=public_report_kinds(),
    )
