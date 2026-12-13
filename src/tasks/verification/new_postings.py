"""Verify new postings and reuse verified near copies where possible."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field, replace
from typing import Any

from api import db, managed_boards, model_calls, verdicts
from api.ai import batch_results
from api.ai.batch_results import progress_counts
from api.config_keys.boards import VERIFY_ANSWERS_BOARD_QUESTIONS, VERIFY_NEAR_COPY_REUSE
from api.verdict_equivalence import answering_models
from core import page_fetches
from core.answers import (
    VERIFICATION_REQUEST,
    FilterDecision,
    VerifyVerdict,
    joint_question_key,
)
from core.batch.specs import BatchResult, BatchSpec
from core.shapes import VERIFY_TASK
from core.verdicts.ledger import decided_custom_urls
from tasks.runtime import batching, consume_result, has_batch_work, run_batched, set_progress
from tasks.verification.near_copies import _reuse_near_copies
from tasks.verification.questions import (
    _joint_spec,
    _row_context,
    _submission_model,
    _verification_spec,
    question_sha256,
    verification_axes,
)
from tasks.verification.selection import _select_postings

logger = logging.getLogger(__name__)


async def handle_verify_new(task_id: int, payload: dict[str, Any]) -> None:
    """Batched replacement for ingest-time closed/clearance checks: one
    half-price call per job yields both verdicts. Idempotent by re-sweep.
    Only successful lines produce verdict rows; anything missed or failed is
    picked up by the next cycle's sweep."""
    specs = []
    if not has_batch_work(task_id):
        rows = page_fetches.resolve(_select_postings(task_id, payload))
        if not rows:
            set_progress(task_id, 0, 0, "nothing to verify")
            return
        if VERIFY_NEAR_COPY_REUSE.read():
            rows = _reuse_near_copies(task_id, rows)
            if not rows:
                set_progress(task_id, 0, 0, "every candidate reused a twin's verdicts")
                return
        specs = _build_specs(rows)
        set_progress(task_id, 0, len(specs), "verify batch submitted")
    results, _ = await run_batched(task_id, VERIFY_TASK, specs)
    for start in range(0, len(results), batching.COLLECT_CHUNK):
        chunk = results[start : start + batching.COLLECT_CHUNK]
        try:
            _record_chunk(task_id, chunk)
        except Exception:
            # The chunk rolled back whole. Per result, everything before a
            # poisoned result commits and the poison raises for the retry.
            logger.warning("Task %s: chunk failed, recording it per result", task_id, exc_info=True)
            for res in chunk:
                with consume_result(task_id, res) as receipt:
                    if receipt.pending:
                        receipt.outcome = _record_result(res)
        done, total = progress_counts(task_id)
        last = start + batching.COLLECT_CHUNK >= len(results)
        set_progress(task_id, done, total, "verified" if last else "verifying")


def _build_specs(rows: list[dict[str, Any]]) -> list[BatchSpec]:
    """One request per posting: joint with the boards' questions where a
    board asks one, verification alone otherwise."""
    model, effort, _ = _submission_model()
    questions = (
        managed_boards.verification_questions(rows, model, effort)
        if VERIFY_ANSWERS_BOARD_QUESTIONS.read()
        else {}
    )
    return [
        _joint_spec(r, questions[r["url"]], model, effort)
        if questions.get(r["url"])
        else _verification_spec(r["url"], r["input_content"], _row_context(r))
        for r in rows
    ]


def _parse_batch_answer(
    custom_id: str, text: str, boards: list[dict[str, Any]]
) -> tuple[VerifyVerdict, dict[int, FilterDecision]] | None:
    """Validate a standalone or joint verification batch reply."""
    try:
        if boards:
            answer = json.loads(text)
            parsed = VERIFICATION_REQUEST.response_model.model_validate(answer["verification"])
            decisions = {
                board["board_id"]: FilterDecision.model_validate(
                    answer[joint_question_key(board["board_id"])]
                )
                for board in boards
            }
            return parsed, decisions
        return VERIFICATION_REQUEST.response_model.model_validate_json(text), {}
    except ValueError, KeyError, TypeError:
        logger.warning("verify_new: unparsable batch output for %s", custom_id)
        return None


@dataclass
class _Settled:
    """What a result must not write again: (url, check) pairs with a closed
    or clearance verdict, and per board (prompt hash, model) the urls it has
    decided. Planning a verdict adds it, so a url twice in one chunk is
    written once, as consuming the two in turn would."""

    checks: set[tuple[str, str]] = field(default_factory=set)
    boards: dict[tuple[str, str], set[str]] = field(default_factory=dict)


def _settled(results: list[BatchResult]) -> _Settled:
    """The verdicts already standing for `results`, in one read for the
    checks and one per board they answer."""
    urls = sorted({res.custom_id for res in results})
    settled = _Settled(
        {
            (row["url"], row["check_type"])
            for row in db.query(
                "SELECT DISTINCT url, check_type FROM verdicts WHERE url = ANY(%s) "
                "AND check_type IN ('closed', 'clearance')",
                (urls,),
            )
        }
        if urls
        else set()
    )
    asked: dict[tuple[str, str], set[str]] = {}
    for res in results:
        job = res.request.context if res.request else None
        for board in (job or {}).get("boards") or []:
            if res.model == board["model"]:
                asked.setdefault((board["prompt_hash"], board["model"]), set()).add(res.custom_id)
    for (prompt_hash, model), board_urls in asked.items():
        settled.boards[prompt_hash, model] = decided_custom_urls(
            sorted(board_urls), prompt_hash, answering_models("custom", model)
        )
    return settled


def _verification_verdicts(
    res: BatchResult,
    job: dict[str, Any],
    parsed: VerifyVerdict,
    parsed_json: str,
    question: str | None,
    settled: _Settled,
) -> list[verdicts.Verdict]:
    """The closed and clearance verdicts the result settles. A verdict
    settled after submission takes precedence over this missing-check
    request, even if its original snapshot asked for it."""
    planned = []
    for check, rejected, reason in verification_axes(parsed):
        if job.get(f"needs_{check}") and (res.custom_id, check) not in settled.checks:
            settled.checks.add((res.custom_id, check))
            planned.append(
                verdicts.Verdict(
                    url=res.custom_id,
                    check_type=check,
                    rejected=rejected,
                    reason=reason,
                    parsed_json=parsed_json,
                    model=res.model,
                    company=job["company"],
                    job_title=job["title"],
                    page_fetch_id=job.get("page_fetch_id"),
                    context="verify-batch",
                    usage={},
                    batched=True,
                    batch_id=res.batch_id,
                    request_sha256=question,
                )
            )
    return planned


def _board_verdicts(
    res: BatchResult,
    job: dict[str, Any],
    boards: list[dict[str, Any]],
    decisions: dict[int, FilterDecision],
    settled: _Settled,
) -> list[verdicts.Verdict]:
    """Managed-board custom verdicts that still match the board's model and
    lack a verdict. A verdict is keyed by the model that gave it; one the
    board did not ask for, or that its own run has bought meanwhile, is not
    written."""
    planned = []
    for board in boards:
        decided = settled.boards.setdefault((board["prompt_hash"], board["model"]), set())
        if res.model != board["model"] or res.custom_id in decided:
            continue
        decided.add(res.custom_id)
        planned.append(
            verdicts.Verdict(
                url=res.custom_id,
                check_type="custom",
                rejected=decisions[board["board_id"]].should_filter,
                reason=None,
                parsed_json=decisions[board["board_id"]].model_dump_json(),
                model=res.model,
                company=job["company"],
                job_title=job["title"],
                instructions=res.request.instructions if res.request else None,
                page_fetch_id=job.get("page_fetch_id"),
                filter_name=f"managed-board:{board['board_id']}",
                prompt_hash=board["prompt_hash"],
                context="verify-batch",
                usage={},
                batched=True,
                batch_id=res.batch_id,
                reasoning_effort=job.get("effort"),
            )
        )
    return planned


def _plan(res: BatchResult, settled: _Settled) -> tuple[str, list[verdicts.Verdict]]:
    """The receipt outcome of one collected result and the verdicts it
    writes. The call's usage rides on the first; the rest share the call."""
    job = res.request.context if res.request else None
    if not job:
        return "unknown_request", []
    if res.error or not res.text:
        return "failed", []
    boards = job.get("boards") or []
    decoded = _parse_batch_answer(res.custom_id, res.text, boards)
    if decoded is None:
        return "invalid_output", []
    parsed, decisions = decoded
    if boards:
        parsed_json = parsed.model_dump_json()
        # Keep the standalone verification question hash so reverify can reuse it.
        question = job.get("verify_question") if res.model == job.get("model") else None
    else:
        parsed_json = res.text
        question = question_sha256(res.model, res.request)
    planned = [
        *_verification_verdicts(res, job, parsed, parsed_json, question, settled),
        *_board_verdicts(res, job, boards, decisions, settled),
    ]
    planned = [
        replace(v, usage=model_calls.batch_usage(res.usage))
        if n == 0
        else replace(v, shared_call=True)
        for n, v in enumerate(planned)
    ]
    return ("written" if planned else "superseded"), planned


def _record_chunk(task_id: int, results: list[BatchResult]) -> None:
    """Write a chunk's verdicts and receipts in one transaction.

    Per result this was about thirteen round trips, which at the ~110 ms
    between a remote worker and the database wrote 43 results a minute: 3,381
    took 80 minutes on 2026-12-01, where a worker beside the database took one.
    A chunk reads what is settled once, writes its verdicts in one statement
    and acknowledges its receipts in one more. Metrics count after commit."""
    with batch_results.consume_results(task_id, results) as receipts:
        pending = [res for res, receipt in zip(results, receipts, strict=True) if receipt.pending]
        settled = _settled(pending)
        written: list[verdicts.Verdict] = []
        for receipt, res in zip((r for r in receipts if r.pending), pending, strict=True):
            receipt.outcome, planned = _plan(res, settled)
            written.extend(planned)
        verdicts.record_ai_verdicts(written)
    for verdict in written:
        verdict.count()


def _record_result(res: BatchResult) -> str:
    """_record_chunk for one result, inside its consume_result."""
    outcome, planned = _plan(res, _settled([res]))
    for verdict in planned:
        verdicts.record_ai_verdict(verdict)
    return outcome
