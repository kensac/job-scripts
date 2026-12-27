"""A posting and the corrections a person makes to one: the classified
location strings, what people reported as wrong, and the fixes."""

from __future__ import annotations

import datetime
from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from api import db, pagination, reports, scoping, task_admission, verdicts
from api import params as params_
from api.config_keys.health import ADMIN_STATS_CACHE_SECONDS
from api.connections import MAX_FIRST, Keyset, PageInfo, decode_cursor, page_of, position_of
from api.identity import AuthedUser
from api.locations import LocationExtract, Place, store
from api.problem import refuse
from api.reports import ReportKind, report_kinds
from api.routers.admin.shared import count_of, require_admin
from api.stale_cache import Stale
from api.task_priority import Priority
from api.updates import NonNullUpdate
from core import catalog
from core.verdicts import reads

router = APIRouter()


class LocationPlace(BaseModel):
    country: str = Field(max_length=2)
    region: str | None = Field(default=None, max_length=2)
    city: str | None = None


class LocationPut(BaseModel):
    """One place through country/region/city, or several through places;
    places wins when both are sent."""

    country: str | None = Field(default=None, max_length=2)
    region: str | None = Field(default=None, max_length=2)
    city: str | None = None
    remote: bool = False
    places: list[LocationPlace] | None = Field(default=None, max_length=20)


class PlacedLocation(BaseModel):
    """One classified location string, as the write left it.

    The display columns are the FIRST place: a string naming three cities is
    three entries in `places`, and `country`/`region`/`city` carry the first
    of them so a list can show something without unpacking the array. A string
    the model could not place has every one of them null.
    """

    text: str
    country: str | None
    region: str | None
    city: str | None
    remote: bool
    places: list[LocationPlace]
    model: str | None


class ClassifiedLocation(PlacedLocation):
    """A list row, which also says when it was classified and how many open
    postings carry the string. The PUT returns neither, so the two shapes are
    two models rather than one with fields that are sometimes there."""

    classified_at: datetime.datetime
    open_postings: int


class ClassifiedLocations(BaseModel):
    """A connection (api.connections). `total_count` counts what the filters
    keep; `total_all` counts the whole table. `unplaced_count` is every string
    the model could not place, and `unplaced_open_postings` the open postings
    carrying one, which no location criterion can match until someone places
    it: the size of the worklist in strings and in postings, whatever the
    filters say."""

    nodes: list[ClassifiedLocation]
    page_info: PageInfo
    total_count: int
    total_all: int
    unplaced_count: int
    unplaced_open_postings: int
    filters: dict[str, list[str]]
    filterable: list[str]


# Open postings per location string. Counting them takes one pass over every
# posting's locations, 3.6 s on production (2026-11-29), so the count is
# served stale like the other catalog-wide admin figures.
_OPEN_POSTINGS_SQL = f"""
    SELECT btrim(loc) AS text, count(*) AS n
    FROM jobs j, unnest(j.locations) AS loc
    WHERE {catalog.IS_AVAILABLE.format(job="j")}
    GROUP BY 1
"""


def _count_open_postings() -> dict[str, int]:
    return {r["text"]: r["n"] for r in db.query(_OPEN_POSTINGS_SQL)}


open_postings: Stale[dict[str, int]] = Stale(_count_open_postings, ADMIN_STATS_CACHE_SECONDS.read)


def warm() -> None:
    """Start counting open postings per location in the background (api.app,
    at startup)."""
    open_postings.warm()


_UNPLACED = "country IS NULL AND NOT remote"

_LOCATION_COLUMNS = "text, country, region, city, remote, places, model, classified_at"

# The whole table is read newest first; classified_at and text are NOT NULL
# and text is the key.
_NEWEST = Keyset(
    sort="classified_at",
    sort_type="timestamptz",
    tie="text",
    tie_type="text",
    descending=True,
    nullable=False,
)


def _with_counts(rows: list[dict[str, Any]], counts: dict[str, int]) -> list[ClassifiedLocation]:
    return [ClassifiedLocation(**r, open_postings=counts.get(r["text"], 0)) for r in rows]


@router.get("/locations")
def list_locations(
    first: int = Query(ge=1, le=MAX_FIRST),
    after: str | None = None,
    q: str | None = Query(default=None, max_length=200),
    unplaced: bool = False,
    user: AuthedUser = Depends(require_admin),
) -> ClassifiedLocations:
    """The classified location strings as a connection; q searches the text.

    Unplaced is a worklist, so it is ordered by what placing a string would
    reach: most open postings first, then the text. Every other read is the
    whole table, newest classification first."""
    search = (q or "").strip()
    query = {"q": search, "unplaced": unplaced}
    position = decode_cursor(after, query) if after else None
    counts = open_postings.get()
    where = ["true"]
    params: dict[str, Any] = {}
    if search:
        where.append("text ILIKE %(q)s")
        params["q"] = db.contains_pattern(search)
    if unplaced:
        where.append(_UNPLACED)
    clause = " AND ".join(where)
    if unplaced:
        # Ordered by a count the table does not hold, so the worklist (1,396
        # strings on production, 2026-11-29) is read whole and cut here.
        worklist = sorted(
            _with_counts(
                db.query(f"SELECT {_LOCATION_COLUMNS} FROM locations WHERE {clause}", params),
                counts,
            ),
            key=lambda r: (-r.open_postings, r.text),
        )
        total = len(worklist)
        if position is not None:
            if not (
                isinstance(position, list)
                and len(position) == 2
                and isinstance(position[0], int)
                and isinstance(position[1], str)
            ):
                raise refuse(400, "INVALID_CURSOR", "the cursor is not from this query")
            mark = (-position[0], position[1])
            worklist = [r for r in worklist if (-r.open_postings, r.text) > mark]
        nodes, page_info = page_of(
            worklist[: first + 1], first, query, lambda r: [r.open_postings, r.text]
        )
    else:
        after_clause = _NEWEST.after(position, params)
        rows = db.query(
            f"SELECT {_LOCATION_COLUMNS} FROM locations WHERE {clause} AND {after_clause} "
            f"ORDER BY {_NEWEST.order_by()} LIMIT %(limit)s",
            params | {"limit": first + 1},
        )
        nodes, page_info = page_of(
            _with_counts(rows, counts),
            first,
            query,
            lambda r: position_of(r.classified_at, r.text),
        )
        total = count_of(f"SELECT COUNT(*) AS c FROM locations WHERE {clause}", params)
    totals = db.query_one(
        f"SELECT COUNT(*) AS total_all, COUNT(*) FILTER (WHERE {_UNPLACED}) AS unplaced "
        "FROM locations"
    )
    unplaced_texts = db.query(f"SELECT text FROM locations WHERE {_UNPLACED}")
    return ClassifiedLocations(
        nodes=nodes,
        page_info=page_info,
        total_count=total,
        total_all=totals["total_all"] if totals else 0,
        unplaced_count=totals["unplaced"] if totals else 0,
        unplaced_open_postings=sum(counts.get(r["text"], 0) for r in unplaced_texts),
        filters=params_.applied(
            q=[search] if search else [], unplaced=["true"] if unplaced else []
        ),
        filterable=["q", "unplaced"],
    )


# The string is the rest of the path: a location can hold a slash ("NYC/SF"),
# and the server decodes %2F before it matches a route.
@router.put("/locations/{text:path}")
def put_location(
    text: str, body: LocationPut, user: AuthedUser = Depends(require_admin)
) -> PlacedLocation:
    """A person's classification of one string, kept over the model's: the
    sweep never re-asks about a string that has a row."""
    location = text.strip()
    store(
        location,
        LocationExtract(
            country=body.country or "",
            region=body.region or "",
            city=body.city or "",
            remote=body.remote,
            places=[
                Place(country=p.country, region=p.region or "", city=p.city or "")
                for p in (body.places or [])
            ],
        ),
        model="admin",
    )
    row = db.query_one_as(
        PlacedLocation,
        "SELECT text, country, region, city, remote, places, model FROM locations WHERE text = %s",
        (location,),
    )
    # store() has just written this row, so it is there.
    assert row is not None
    return row


class ReportedPosting(BaseModel):
    """A report somebody filed about a posting, with enough of the posting and
    the person beside it that the queue reads without a second request.

    `corrections` is what the reporter says the right answer is, shaped by the
    kind of report, so it is not declared further. `posting_closed` is not a
    column: it is the latest closed verdict for the url, which is what decides
    whether the drawer offers to close it.

    A report from a visitor to a public list has no `user_id`; it names the
    list (`job_list_slug`, `job_list_name`) and carries the `contact` the
    visitor chose to leave, which is null when they left none.
    """

    id: int
    user_id: int | None
    job_id: int
    kind: str
    message: str
    corrections: dict[str, Any] | None
    status: str
    resolution_note: str | None
    created_at: datetime.datetime
    resolved_at: datetime.datetime | None
    reporter_email: str | None
    reporter_name: str | None
    job_list_slug: str | None
    job_list_name: str | None
    contact: str | None
    url: str
    company: str
    title: str
    source: str
    extraction_status: str | None
    posting_closed: bool


class ReportQueue(BaseModel):
    """`can_close_posting` tells the drawer this build has the close route, so
    it offers the action rather than discovering a 404."""

    rows: list[ReportedPosting]
    page: int
    page_size: int
    total: int
    has_more: bool
    report_kinds: list[ReportKind]
    can_close_posting: bool
    filters: dict[str, list[str]]
    filterable: list[str]


@router.get("/reports")
def list_reports(
    status: str = "open",
    users: str | None = Query(default=None, alias="user"),
    page: int = 1,
    page_size: int = 50,
    user: AuthedUser = Depends(require_admin),
) -> ReportQueue:
    paging = pagination.Page.from_params(page, page_size, maximum=200)
    ids = scoping.user_ids(users)
    statuses = [] if status.strip() == "all" else params_.csv(status)
    clauses = ["r.status = ANY(%(status)s)"] if statuses else []
    if ids:
        clauses.append(scoping.column("r.user_id"))
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    total = count_of(
        f"SELECT COUNT(*) AS c FROM reports r {where}", {"status": statuses, "user_ids": ids}
    )
    rows = db.query_as(
        ReportedPosting,
        f"""
        SELECT r.id, r.user_id, r.job_id, r.kind, r.message, r.corrections, r.status,
               r.resolution_note, r.created_at, r.resolved_at,
               u.email AS reporter_email, u.name AS reporter_name,
               b.slug AS job_list_slug, b.name AS job_list_name, r.contact,
               j.url, j.company, j.title, j.source,
               (SELECT p.status FROM posting_uploads p WHERE p.job_id = j.id) AS extraction_status,
               COALESCE(c.status = 'rejected', FALSE) AS posting_closed
        FROM reports r
        LEFT JOIN users u ON u.id = r.user_id
        LEFT JOIN managed_boards b ON b.id = r.managed_board_id
        JOIN jobs j ON j.id = r.job_id
        LEFT JOIN LATERAL ({reads.latest("j.url", "closed")}) c ON TRUE
        {where}
        ORDER BY r.id DESC LIMIT %(limit)s OFFSET %(offset)s
        """,
        {
            "status": statuses,
            "user_ids": ids,
            "limit": paging.size,
            "offset": paging.offset,
        },
    )
    return ReportQueue(
        rows=rows,
        **paging.metadata(total),
        report_kinds=report_kinds(),
        # The drawer offers "close this posting" only on a build that has it.
        can_close_posting=True,
        filters=params_.applied(status=statuses, user=scoping.echo(ids)),
        filterable=["status", "user"],
    )


class ResolveReport(BaseModel):
    action: str
    note: str = ""


class ReportResolved(BaseModel):
    id: int
    status: str


@router.post("/reports/{report_id}/resolve")
def resolve_report(
    report_id: int, body: ResolveReport, user: AuthedUser = Depends(require_admin)
) -> ReportResolved:
    if body.action not in ("resolved", "dismissed"):
        raise refuse(400, "INVALID_ACTION", "action must be resolved or dismissed")
    row = reports.resolve_report(report_id, body.action, body.note)
    if row:
        return ReportResolved(**row)
    current = db.query_one("SELECT status FROM reports WHERE id = %s", (report_id,))
    if current is None:
        raise refuse(404, "NOT_FOUND", "unknown report")
    raise refuse(409, "ALREADY_ANSWERED", f"this report is already {current['status']}")


class JobCorrection(BaseModel):
    company: NonNullUpdate[str] = None
    title: NonNullUpdate[str] = None
    locations: NonNullUpdate[list[str]] = None
    terms: NonNullUpdate[list[str]] = None
    active: NonNullUpdate[bool] = None


class CorrectedJob(BaseModel):
    """The catalog row as the correction left it. Only the fields a person may
    correct come back, plus the url and id that identify which row moved."""

    id: int
    url: str
    company: str
    title: str
    locations: list[str]
    terms: list[str]
    active: bool


@router.patch("/jobs/{job_id}")
def patch_catalog_job(
    job_id: int, body: JobCorrection, user: AuthedUser = Depends(require_admin)
) -> CorrectedJob:
    fields = body.model_dump(exclude_unset=True)
    if not fields:
        raise refuse(400, "EMPTY_PATCH", "no fields to update")
    row = catalog.correct_posting(job_id, fields)
    if not row:
        raise refuse(404, "NOT_FOUND", "unknown job")
    return CorrectedJob.model_validate(row)


class ClosePostingBody(BaseModel):
    reason: str = Field(default="", max_length=500)


class PostingClosed(BaseModel):
    """`reason` is what was recorded on the verdict, which is the admin's note
    with who wrote it prefixed, not the note as sent."""

    job_id: int
    url: str
    posting_closed: bool
    reason: str


@router.post("/jobs/{job_id}/close")
def close_posting(
    job_id: int, body: ClosePostingBody, user: AuthedUser = Depends(require_admin)
) -> PostingClosed:
    """An admin asserts the posting is closed, for everyone.

    The same mechanism the closed check uses: a verdict row, latest per url,
    that every board reads at visibility time. So the posting leaves every
    board on the next read, nothing re-runs, and the row records who said so
    and why. Not `active`: that is the catalog's fact about whether the board
    still lists it, and a board can keep listing a posting that should never
    have passed.
    """
    job = db.query_one("SELECT url, company, title FROM jobs WHERE id = %s", (job_id,))
    if not job:
        raise refuse(404, "NOT_FOUND", "unknown job")
    reason = f"closed by admin {user.email}" + (
        f": {body.reason.strip()}" if body.reason.strip() else ""
    )
    verdicts.record_manual(
        url=job["url"],
        check_type="closed",
        rejected=True,
        reason=reason,
        company=job["company"] or "",
        job_title=job["title"] or "",
        context="admin",
    )
    return PostingClosed(job_id=job_id, url=job["url"], posting_closed=True, reason=reason)


class ReparseQueued(BaseModel):
    task_id: int


@router.post("/jobs/{job_id}/reparse")
def reparse_job(job_id: int, user: AuthedUser = Depends(require_admin)) -> ReparseQueued:
    job = db.query_one("SELECT id FROM jobs WHERE id = %s", (job_id,))
    if not job:
        raise refuse(404, "NOT_FOUND", "unknown job")
    admission = task_admission.enqueue(
        "extract_upload",
        {"job_id": job_id},
        {"user_id": user.id, "force": True},
        priority=Priority.INTERACTIVE,
    )
    if admission.conflict:
        raise refuse(
            409,
            "IN_PROGRESS",
            "this posting is already being parsed",
            task_id=admission.conflict.id,
        )
    # Not a conflict, so admission queued one and named it.
    assert admission.task_id is not None
    return ReparseQueued(task_id=admission.task_id)
