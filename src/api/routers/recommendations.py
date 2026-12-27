"""The For you page: recent tech postings a person has not touched, in the
order of their taste model, and the postings nearest to one posting.

Open to admins only. It ranks the whole catalog past the person's board, and
seeing a posting that is not on one's board is something visibility grants
administrators alone (docs/agents/visibility.md); a person acts on a posting
from here through the board's own row writer, PATCH /user/jobs/{id}, which
already lets anyone pin a public catalog posting.
"""

from __future__ import annotations

import datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel

from api import db, embedding_settings, for_you, user_settings
from api.connections import MAX_FIRST, PageInfo, cursor_for, decode_cursor
from api.identity import AuthedUser
from api.problem import refuse
from api.queue import enqueue
from api.routers.admin.shared import require_admin
from api.task_admission import ACTIVE_STATUSES
from api.task_admission import enqueue as admit
from api.task_priority import Priority
from core import recommendations, taste
from core.tech_scope import ForYouScope

router = APIRouter()

# A page the client asks for when it names none: about a screen of cards.
DEFAULT_FIRST = 25


class Pay(BaseModel):
    min: int | None
    max: int | None
    period: str | None
    currency: str | None


class LikeApplication(BaseModel):
    """The application a posting is nearest to, and how near (cosine)."""

    job_id: int
    title: str
    company: str
    similarity: float


class Copy(BaseModel):
    """Another listing of the same job: reposted, in another city, on
    another board."""

    job_id: int
    url: str
    company: str
    title: str
    locations: list[str]


class Recommendation(BaseModel):
    job_id: int
    url: str
    company: str
    title: str
    locations: list[str]
    posted: datetime.datetime | None
    pay: Pay | None
    # The share of the person's pool this posting ranks above.
    match: float
    like: LikeApplication | None
    # A copy of something the person applied to: near text
    # (core.recommendations.NEAR_COPY) and the same job (JobIdentity).
    applied_copy: bool
    # What the person's enabled filters said: every one kept it or one of its
    # copies, or not all of them have judged it yet; None when they have none switched on.
    filter: Literal["kept", "unchecked"] | None
    # Its copies ranked below it in the pool, folded into this row: a posting
    # with a copy ranked above it is never a row of its own (api.for_you).
    copies: list[Copy]


class TasteModel(BaseModel):
    id: int
    trained_at: datetime.datetime
    applied: int
    held_out_roc_auc: float
    held_out_in_top_share: float
    top_share: float


class Recommendations(BaseModel):
    nodes: list[Recommendation]
    page_info: PageInfo
    total_count: int
    # What the person's For you ranks (user_settings.for_you_scope). Null
    # ranks nothing: no model is fitted and no posting listed until they
    # choose a scope in their settings.
    scope: ForYouScope | None
    model: TasteModel | None
    # A model is being fitted: there is none, or the one shown is a day old.
    training: bool
    # Why today's fit failed, when it did; the page asks again tomorrow.
    fit_failed: str | None = None
    # Why there is no ranking at all: postings cannot be embedded yet
    # (api.embedding_settings.unavailable), so nothing is fitted or ranked.
    unavailable: str | None = None


class Rebuild(BaseModel):
    """The fit a rebuild queued. The page reads its progress from
    GET /user/recommendations, whose `training` holds until the fit and the
    ranking after it land."""

    task_id: int
    training: bool


class SimilarPosting(BaseModel):
    job_id: int
    url: str
    company: str
    title: str
    locations: list[str]
    posted: datetime.datetime | None
    pay: Pay | None
    similarity: float


class SimilarPostings(BaseModel):
    nodes: list[SimilarPosting]
    page_info: PageInfo
    total_count: int


def _pay(row: dict[str, Any]) -> Pay | None:
    if row["comp_min"] is None and row["comp_max"] is None:
        return None
    return Pay(
        min=row["comp_min"],
        max=row["comp_max"],
        period=row["comp_period"],
        currency=row["comp_currency"],
    )


def _first(first: int | None) -> int:
    if first is not None and not 0 < first <= MAX_FIRST:
        raise refuse(400, "INVALID_FIRST", f"first must be between 1 and {MAX_FIRST}")
    return first or DEFAULT_FIRST


def _embedding_model() -> str:
    """The instance's embedding model, refusing when postings cannot be
    embedded, so a read never asks for a fit nothing can make."""
    reason = embedding_settings.unavailable()
    if reason is not None:
        raise refuse(409, "EMBEDDINGS_OFF", reason)
    return embedding_settings.endpoint().model


def _model(user_id: int, embedding_model: str) -> tuple[TasteModel | None, bool, str | None]:
    """The person's taste model, whether a fit is under way, and why the last
    one failed when it did. A fit is asked for when they have none, or theirs
    was fitted before today (UTC), the day the schedule refits on; one
    scheduled fit a person a day, so a failed one stands until tomorrow or
    until the person asks again (POST /user/recommendations/rebuild)."""
    row = db.query_one(taste.latest_sql(), {"user_id": user_id, "embedding_model": embedding_model})
    today = datetime.datetime.now(datetime.UTC).date()
    if row is None or row["trained_at"].astimezone(datetime.UTC).date() < today:
        key = f"train-taste:{user_id}:{today.isoformat()}"
        enqueue(
            "train_taste",
            {"cycle": today.isoformat(), "user_id": user_id},
            dedupe_key=key,
            priority=Priority.INTERACTIVE,
        )
    # The person's latest fit, scheduled or asked for: running, or failed
    # after the model shown was fitted.
    fit = db.query_one(
        "SELECT status, error, created_at FROM tasks WHERE kind = 'train_taste' "
        "AND (payload->>'user_id')::bigint = %s ORDER BY id DESC LIMIT 1",
        (user_id,),
    )
    training = fit is not None and fit["status"] in ACTIVE_STATUSES
    failed = None
    if (
        fit is not None
        and fit["status"] == "failed"
        and (row is None or fit["created_at"] > row["trained_at"])
    ):
        failed = fit["error"] or "the fit failed"
    if row is None:
        return None, training, failed
    evaluation = row["evaluation"]
    return (
        TasteModel(
            id=row["id"],
            trained_at=row["trained_at"],
            applied=row["examples"]["applied"],
            held_out_roc_auc=evaluation["held_out_roc_auc"],
            held_out_in_top_share=evaluation["held_out_in_top_share"],
            top_share=evaluation["top_share"],
        ),
        training,
        failed,
    )


def _ranking(user_id: int, model: TasteModel) -> bool:
    """Ask for the person's ranking to be computed when it was not computed
    with their latest model; whether it is being computed."""
    run = db.query_one("SELECT model_id FROM recommendation_runs WHERE user_id = %s", (user_id,))
    if run is not None and run["model_id"] == model.id:
        return False
    enqueue(
        "rank_for_you",
        {"user_id": user_id, "model_id": model.id},
        dedupe_key=f"rank-for-you:{user_id}:model-{model.id}",
        priority=Priority.INTERACTIVE,
    )
    return True


def _copies_by_posting(ids: list[int], params: dict[str, Any]) -> dict[int, list[Copy]]:
    """The copies folded into each ranked posting on the page, by its id."""
    copies: dict[int, list[Copy]] = {}
    for c in db.query(for_you.COPIES, {**params, "ids": ids}) if ids else []:
        copies.setdefault(c["copy_of"], []).append(
            Copy(
                job_id=c["id"],
                url=c["url"],
                company=c["company"],
                title=c["title"],
                locations=c["locations"] or [],
            )
        )
    return copies


def _nearest_applications(
    urls: list[str], user_id: int, embedding_model: str
) -> dict[str, dict[str, Any]]:
    """The person's application nearest to each posting, by posting url."""
    if not urls:
        return {}
    return {
        r["url"]: r
        for r in db.query(
            recommendations.nearest_application_sql(),
            {"urls": urls, "user_id": user_id, "embedding_model": embedding_model},
        )
    }


def _applied_copies(rows: list[dict[str, Any]], user_id: int, embedding_model: str) -> set[str]:
    """The urls of the postings on the page that are a copy of an application:
    near text and the same job (core.recommendations.JobIdentity)."""
    if not rows:
        return set()
    by_url = {r["url"]: recommendations.JobIdentity.of_row(r) for r in rows}
    return {
        a["url"]
        for a in db.query(
            recommendations.applied_near_sql(),
            {
                "urls": list(by_url),
                "user_id": user_id,
                "near_copy": recommendations.NEAR_COPY,
                "embedding_model": embedding_model,
            },
        )
        if by_url[a["url"]].same_job(recommendations.JobIdentity.of_row(a))
    }


def _recommendation(
    row: dict[str, Any],
    like: dict[str, Any] | None,
    copies: list[Copy],
    *,
    applied_copy: bool,
    has_filter: bool,
) -> Recommendation:
    return Recommendation(
        job_id=row["id"],
        url=row["url"],
        company=row["company"],
        title=row["title"],
        locations=row["locations"] or [],
        posted=row["posted"],
        pay=_pay(row),
        match=1 - (row["rank"] - 1) / row["postings"],
        like=LikeApplication(
            job_id=like["job_id"],
            title=like["title"],
            company=like["company"],
            similarity=float(like["similarity"]),
        )
        if like
        else None,
        applied_copy=applied_copy,
        filter=("kept" if row["kept"] else "unchecked") if has_filter else None,
        copies=copies,
    )


@router.get("/user/recommendations")
def recommendations_page(
    first: int | None = Query(None),
    after: str | None = Query(None),
    kept_only: bool = Query(False),
    user: AuthedUser = Depends(require_admin),
) -> Recommendations:
    """The person's recent tech postings they have not touched, held to their
    board's conditions (api.for_you.GATE), best match first: each with the
    application it is nearest to, whether it is a copy of one, what their
    enabled filters said, and its own copies folded in. Read from
    the person's computed ranking (tasks.for_you); total_count counts its
    rows. With postings that cannot be embedded yet, there is nothing, and
    `unavailable` says why."""
    limit = _first(first)
    scope = user_settings.for_you_scope(user.id)
    reason = embedding_settings.unavailable()
    if scope is None or reason is not None:
        return Recommendations(
            nodes=[],
            page_info=PageInfo(end_cursor=None, has_next_page=False),
            total_count=0,
            scope=scope,
            model=None,
            training=False,
            unavailable=reason,
        )
    embedding_model = embedding_settings.endpoint().model
    model, training, fit_failed = _model(user.id, embedding_model)
    empty = Recommendations(
        nodes=[],
        page_info=PageInfo(end_cursor=None, has_next_page=False),
        total_count=0,
        scope=scope,
        model=model,
        training=training,
        fit_failed=fit_failed,
    )
    if model is None:
        return empty
    training = _ranking(user.id, model) or training
    run = db.query_one("SELECT run_id FROM recommendation_runs WHERE user_id = %s", (user.id,))
    if run is None:
        return empty.model_copy(update={"training": True})
    query = {"q": "recommendations", "run": run["run_id"], "kept_only": kept_only}
    after_rank = decode_cursor(after, query) if after else None
    params = {"user_id": user.id, "kept_only": kept_only, "after_rank": after_rank}
    rows = db.query(for_you.PAGE, {**params, "limit": limit + 1})
    more = len(rows) > limit
    rows = rows[:limit]
    copies = _copies_by_posting([r["id"] for r in rows], params)
    nearest = _nearest_applications([r["url"] for r in rows], user.id, embedding_model)
    applied = _applied_copies(rows, user.id, embedding_model)
    has_filter = for_you.has_filter(user.id)
    nodes = [
        _recommendation(
            r,
            nearest.get(r["url"]),
            copies.get(r["id"], []),
            applied_copy=r["url"] in applied,
            has_filter=has_filter,
        )
        for r in rows
    ]
    total = db.query_one(for_you.ROWS, params)
    return Recommendations(
        nodes=nodes,
        page_info=PageInfo(
            end_cursor=cursor_for(query, rows[-1]["rank"]) if rows else None,
            has_next_page=more,
        ),
        total_count=total["n"] if total else 0,
        scope=scope,
        model=model,
        training=training,
        fit_failed=fit_failed,
    )


@router.get("/user/jobs/{job_id}/similar")
def similar_postings(
    job_id: int,
    first: int | None = Query(None),
    after: str | None = Query(None),
    user: AuthedUser = Depends(require_admin),
) -> SimilarPostings:
    """The rows of the person's ranking nearest to one posting, less its
    copies (near text and the same job, core.recommendations.JobIdentity),
    nearest first. Another row however near is another job, so it is listed.
    A person whose For you ranks nothing has no rows to list. Refused with
    409 EMBEDDINGS_OFF while postings cannot be embedded."""
    limit = _first(first)
    if user_settings.for_you_scope(user.id) is None:
        return SimilarPostings(
            nodes=[], page_info=PageInfo(end_cursor=None, has_next_page=False), total_count=0
        )
    embedding_model = _embedding_model()
    target = db.query_one(
        "SELECT j.company, j.title, j.locations FROM jobs j "
        "JOIN posting_embeddings pe ON pe.url = j.url AND pe.model = %s WHERE j.id = %s",
        (embedding_model, job_id),
    )
    if not target:
        raise refuse(404, "NOT_FOUND", "no embedded posting with that id")
    identity = recommendations.JobIdentity.of_row(target)
    near = {
        "user_id": user.id,
        "job_id": job_id,
        "near_copy": recommendations.NEAR_COPY,
        "embedding_model": embedding_model,
    }
    copies = [
        r["id"]
        for r in db.query(for_you.NEAR_ROWS, near)
        if identity.same_job(recommendations.JobIdentity.of_row(r))
    ]
    query = {"q": "similar", "job": job_id}
    after_distance, after_id = decode_cursor(after, query) if after else (None, None)
    rows = db.query(
        for_you.SIMILAR,
        {
            "user_id": user.id,
            "job_id": job_id,
            "copies": copies,
            "after_distance": after_distance,
            "after_id": after_id,
            "limit": limit + 1,
            "embedding_model": embedding_model,
        },
    )
    more = len(rows) > limit
    rows = rows[:limit]
    last = rows[-1] if rows else None
    return SimilarPostings(
        nodes=[
            SimilarPosting(
                job_id=r["id"],
                url=r["url"],
                company=r["company"],
                title=r["title"],
                locations=r["locations"] or [],
                posted=r["posted"],
                pay=_pay(r),
                similarity=1 - float(r["distance"]),
            )
            for r in rows
        ],
        page_info=PageInfo(
            end_cursor=cursor_for(query, [float(last["distance"]), last["id"]]) if last else None,
            has_next_page=more,
        ),
        total_count=rows[0]["total"] if rows else 0,
    )


@router.post("/user/recommendations/rebuild")
def rebuild_recommendations(user: AuthedUser = Depends(require_admin)) -> Rebuild:
    """Fit the person's taste model again now, rather than at tomorrow's
    scheduled fit: after new applications, or after a fit that failed. The
    fit is local (core.taste, a logistic regression on stored posting
    embeddings) and calls no model, so it costs nothing but worker time.
    When it lands, the next read ranks with the new model as usual. One fit
    a person at a time: a second while one is queued or running is refused
    with 409 FIT_RUNNING and that task's id; none for a person whose For you
    ranks nothing (409 FOR_YOU_OFF) or while postings cannot be embedded
    (409 EMBEDDINGS_OFF)."""
    if user_settings.for_you_scope(user.id) is None:
        raise refuse(
            409, "FOR_YOU_OFF", "For you ranks nothing until you choose a scope in your settings"
        )
    _embedding_model()
    admission = admit(
        "train_taste", {"user_id": user.id}, {"cycle": "rebuild"}, priority=Priority.INTERACTIVE
    )
    if admission.conflict is not None:
        raise refuse(
            409,
            "FIT_RUNNING",
            "your ranking is already being rebuilt",
            task_id=admission.conflict.id,
        )
    if admission.task_id is None:
        raise refuse(409, "FIT_RUNNING", "your ranking is already being rebuilt")
    return Rebuild(task_id=admission.task_id, training=True)
