"""An on-demand explanation of a posting verdict."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from api import clearance_check, db
from api.ai import access as ai_access
from api.auth import require_user
from api.board.access import require_visible_job
from api.identity import AuthedUser
from api.problem import AI_REFUSALS, refuse
from api.reports import request_recheck
from core import verdict_reads

router = APIRouter()

# What a posting check answered. The queries and writers that use one restrict
# to these two, so a third value cannot arrive without their contracts changing.
Verdict = Literal["passed", "rejected"]


class Explained(BaseModel):
    """One check re-run on purpose, with the reasoning the cheap path skips.

    `refetched` and `closure_signal` are present only when the content could
    not be fetched and the fetch itself said why: a 404 or a removal notice is
    an answer about the posting, not a failure to get one."""

    check: str
    status: Verdict
    reason: str | None
    refetched: bool | None = None
    closure_signal: str | None = None


class ExplainBody(BaseModel):
    check: str


@dataclass(frozen=True)
class _CheckPlan:
    """What to run for one requested check, and where its answer is recorded."""

    instructions: str
    response_model: type[Any]
    verdict_of: Callable[[Any], tuple[bool, str | None]]
    # The check_type the answer is recorded under.
    check_type: str
    # The shared posting check whose standing verdict this run is compared
    # with; None for a person's own filter, whose answer is theirs alone.
    shared_check: str | None = None
    filter_name: str | None = None
    prompt_hash: str | None = None


def _plan_check(check: str, user_id: int) -> _CheckPlan:
    """Resolve a requested check: a shared posting check by name, or one of
    the caller's own filters as `filter:<id>`."""
    from core.answers import FilterVerdict
    from core.checks import POSTING_CHECKS
    from core.filters import build_custom_instructions

    spec = POSTING_CHECKS.get(check)
    if spec and spec.name == "clearance" and not clearance_check.enabled():
        # The instance does not apply the check, so nothing would read the
        # answer, and a disagreement would queue a re-verification for it.
        raise refuse(400, "INVALID_CHECK", "this instance does not check clearance")
    if spec:
        return _CheckPlan(
            instructions=spec.instructions,
            response_model=spec.response_model,
            verdict_of=spec.verdict_of,
            # ai_queries has no user column and every board takes the latest
            # closed and clearance row per url, so a row under the shared name
            # from this caller's model (any key, any base_url) would decide the
            # posting for everyone. A distinct name keeps the audit row and
            # leaves the shared verdict to the fleet.
            check_type=f"explain:{spec.name}",
            shared_check=spec.name,
        )
    if check.startswith("filter:"):
        # Compared as text so a malformed id is an unknown filter, not a 500.
        flt = db.query_one(
            "SELECT name, prompt, on_ambiguous, prompt_hash FROM user_filters "
            "WHERE user_id = %s AND id::text = %s",
            (user_id, check.removeprefix("filter:")),
        )
        if not flt:
            raise refuse(404, "NOT_FOUND", "unknown filter")
        return _CheckPlan(
            instructions=build_custom_instructions(flt["prompt"], flt["on_ambiguous"]),
            response_model=FilterVerdict,
            verdict_of=lambda verdict: (verdict.should_filter, verdict.reason),
            check_type="custom",
            filter_name=f"user{user_id}:{flt['name']}",
            prompt_hash=flt["prompt_hash"],
        )
    raise refuse(
        400,
        "INVALID_CHECK",
        f"check must be one of {', '.join(POSTING_CHECKS)}, or filter:<id>",
    )


@router.post("/user/jobs/{job_id}/explain", responses=AI_REFUSALS)
async def explain_check(
    job_id: int, body: ExplainBody, user: AuthedUser = Depends(require_user)
) -> Explained:
    """On-demand debugging: re-runs one check with the reason-ful schema and
    fuller reasoning (default verdicts skip reasons to save output tokens), on
    the caller's own model settings, and returns the reason.

    A custom filter's verdict is the caller's own and is recorded as one. A
    closed or clearance verdict is shared by every board, so the caller's run
    is recorded under `explain:<check>`, which no board reads, and an answer
    that disagrees with the standing verdict queues a fleet recheck of the
    posting (at most one per posting per day) instead of replacing it."""
    import dataclasses

    from api import budget, model_calls
    from api.ai import verdicts
    from core.answer_inputs import LIVE_CHECK_INPUT_CHARS

    # The gate keeps another person's private upload unreadable. It does not
    # make this caller's model an authority on a posting everyone sees: that
    # is what recording shared checks under explain:<check> is for.
    job = require_visible_job(user, job_id, "j.id, j.url, j.company, j.title")
    plan = _plan_check(body.check, user.id)

    fresh, closure_signal = await verdicts.refresh_page(
        job["url"], company=job["company"], job_title=job["title"], context="explain"
    )
    if fresh is None:
        gone = db.query_one(
            "SELECT status, reason FROM ai_queries WHERE url = %s AND check_type = 'closed' "
            "ORDER BY id DESC LIMIT 1",
            (job["url"],),
        )
        if closure_signal:
            return Explained(
                check=body.check,
                status="rejected",
                reason=(gone or {}).get("reason", ""),
                refetched=True,
                closure_signal=closure_signal,
            )
        raise refuse(409, "NO_CONTENT", "could not fetch this posting just now")
    cfg = ai_access.require_config(user)
    cfg = dataclasses.replace(cfg, params={**cfg.params, "reasoning_effort": "medium"})

    parsed, _usage = await verdicts.run_check(
        cfg,
        url=job["url"],
        check_type=plan.check_type,
        instructions=plan.instructions,
        input_text=fresh.text[:LIVE_CHECK_INPUT_CHARS],
        response_model=plan.response_model,
        verdict_of=plan.verdict_of,
        booking=budget.Booking(model_calls.Payer(user_id=user.id), cfg.key_source, "explain"),
        page_fetch_id=fresh.fetch_id,
        company=job["company"],
        job_title=job["title"],
        filter_name=plan.filter_name,
        prompt_hash=plan.prompt_hash,
        context="explain",
    )
    if parsed is None:
        # run_check records the 'failed' row and returns None when the model
        # produces no parseable output; the tokens are already spent, so this
        # must read as a real outcome rather than an unhandled AttributeError.
        raise refuse(502, "NO_VERDICT", "the model returned no usable answer; try again")
    rejected, reason = plan.verdict_of(parsed)
    status: Verdict = "rejected" if rejected else "passed"
    if plan.shared_check is not None:
        standing = verdict_reads.read_latest(job["url"], plan.shared_check)
        if not standing or standing.status != status:
            request_recheck(job)
    return Explained(check=body.check, status=status, reason=reason)
