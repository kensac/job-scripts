"""Measure one AI step across models and efforts, on a sample, through the
production path.

The step declarations here build each request with the step's own
instructions, schema and input, because a comparison that builds its own
requests measures something production never sends: the 2026-09-06 filter
comparison fed every request the posting's first line, and its wrong headline
was nearly acted on. `score` reports per arm (model and effort): cost,
tokens, parse failures, and agreement with a reference arm and with what
production decided. The sample is drawn by seed, so the same postings can be
re-measured later. `tools.evaluation.run_experiment` is the only caller.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel

from api import clearance_check, db
from core import catalog, page_fetches, verdict_reads
from core.page_fetches import CONTENT_LATERAL
from core.providers import registry
from core.reach import AI_ELIGIBLE_JOB

Params = dict[str, Any]
Posting = dict[str, Any]
Comparison = dict[str, Any]
Deployed = dict[str, Comparison]


@dataclass(frozen=True, slots=True)
class ExperimentStep:
    """One measurable step: how its request is built from the run's params and
    a posting, and how its answer and production's are put in one comparable
    shape (`project` for an arm's answer, `load_deployed` for production's)."""

    instructions: Callable[[Params], str]
    answer_model: type[BaseModel]
    build_input: Callable[[Posting], str]
    max_output_tokens: int
    project: Callable[[Comparison], Comparison]
    load_deployed: Callable[[list[str], Params], Deployed]


def _filter_prompt(params: Params) -> tuple[str, str] | None:
    """The filter step's prompt and ambiguity rule: a search preset's
    (core.search_presets), which lives in code and so is measured without a
    filter row, or a stored filter's."""
    from core import search_presets

    if params.get("preset"):
        preset = search_presets.PRESETS.get(params["preset"])
        if preset is None:
            raise LookupError(f"search presets are {sorted(search_presets.PRESETS)}")
        return preset.prompt, preset.on_ambiguous
    row = db.query_one(
        "SELECT prompt, on_ambiguous FROM user_filters WHERE id = %s", (params.get("filter_id"),)
    )
    return (row["prompt"], row["on_ambiguous"]) if row else None


def _filter_instructions(params: dict[str, Any]) -> str:
    from core.filters import build_custom_decision_instructions

    prompt = _filter_prompt(params)
    if prompt is None:
        raise LookupError("experiment on filter needs --preset or the filter_id of a filter")
    return build_custom_decision_instructions(*prompt)


def _posting_input(posting: Posting) -> str:
    from core.filters import build_custom_input

    return build_custom_input(posting["company"], posting["title"], posting["input_content"])


def _filter_fields(answer: Comparison) -> Comparison:
    return {"should_filter": answer.get("should_filter")}


def _verify_fields(answer: Comparison) -> Comparison:
    return {
        "is_closed": answer.get("is_closed"),
        "requires_clearance_or_restrictions": answer.get("requires_clearance_or_restrictions"),
    }


def _comp_fields(answer: Comparison) -> Comparison:
    return {
        "has_comp": answer.get("has_comp"),
        "comp_min": answer.get("comp_min"),
        "comp_max": answer.get("comp_max"),
        "period": answer.get("period"),
    }


def _requirements_fields(answer: Comparison) -> Comparison:
    return {
        "degree_min": answer.get("degree_min") or "",
        "degree_required": bool(answer.get("degree_required")),
        "seniority": answer.get("seniority") or "",
        "employment_type": answer.get("employment_type") or "",
        "clearance": answer.get("clearance") or "",
        "yoe_min": answer.get("yoe_min"),
        "skills_required": sorted(skill.lower() for skill in (answer.get("skills_required") or [])),
    }


def steps() -> Mapping[str, ExperimentStep]:
    """The measurable steps: how each builds its request and which fields of
    its answer are compared. Imported lazily so the schemas are loaded only
    when an experiment needs the declarations."""
    from core.answers import VERIFICATION_REQUEST, FilterDecision
    from core.derivations.compensation import COMP_INPUT_CHARS, COMP_INSTRUCTIONS, CompExtract
    from core.derivations.requirements import (
        REQUIREMENTS_INPUT_CHARS,
        REQUIREMENTS_INSTRUCTIONS,
        RequirementsExtract,
    )
    from core.shapes import COMP_TASK, REQUIREMENTS_TASK

    return {
        "filter": ExperimentStep(
            instructions=_filter_instructions,
            answer_model=FilterDecision,
            build_input=_posting_input,
            max_output_tokens=6000,
            project=_filter_fields,
            load_deployed=_filter_deployed,
        ),
        "verify": ExperimentStep(
            instructions=lambda params: VERIFICATION_REQUEST.instructions,
            answer_model=VERIFICATION_REQUEST.response_model,
            build_input=lambda posting: VERIFICATION_REQUEST.build_input(posting["input_content"]),
            max_output_tokens=VERIFICATION_REQUEST.max_output_tokens,
            project=_verify_fields,
            load_deployed=_verify_deployed,
        ),
        "comp": ExperimentStep(
            instructions=lambda params: COMP_INSTRUCTIONS,
            answer_model=CompExtract,
            build_input=lambda posting: posting["input_content"][:COMP_INPUT_CHARS],
            max_output_tokens=COMP_TASK.max_output_tokens,
            project=_comp_fields,
            load_deployed=_comp_deployed,
        ),
        "requirements": ExperimentStep(
            instructions=lambda params: REQUIREMENTS_INSTRUCTIONS,
            answer_model=RequirementsExtract,
            build_input=lambda posting: posting["input_content"][:REQUIREMENTS_INPUT_CHARS],
            max_output_tokens=REQUIREMENTS_TASK.max_output_tokens,
            project=_requirements_fields,
            load_deployed=_requirements_deployed,
        ),
    }


def arm_name(model: str, effort: str, label: str | None = None) -> str:
    """An arm's key in a run's results, `model@effort`. `label` names the checkout a run came from, so the same arm measured
    on main and on a branch can be scored side by side."""
    return f"{label}:{model}@{effort}" if label else f"{model}@{effort}"


def arm_refusal(model: str, effort: str) -> str | None:
    """Why an arm cannot run, or None. A batch fails whole on a rejected
    effort, so an arm the model refuses is dropped before submission."""
    declared = registry.model(model)
    if declared is None:
        return "unknown model"
    reasoning = declared.reasoning
    if reasoning.accepts and effort not in reasoning.accepts:
        return f"{model} does not accept effort {effort}"
    if effort in reasoning.rejects:
        return f"{model} rejects effort {effort}"
    return None


# About a third of eligible postings are verified open (2026-10-10), so one
# chunk covers a sample of a few hundred.
_SAMPLE_CHUNK = 1000


def sample(n: int, seed: str) -> list[dict[str, Any]]:
    """n verified-open postings with content, in an order fixed by the seed,
    so a later run measures the same postings.

    The draw orders the eligible postings first and checks verdicts and
    content a chunk at a time, stopping at n. One query that filtered and
    joined content before ordering read page text for every verified-open
    posting and passed a 300 s statement timeout on production (161,623 of
    481,709 eligible, 2026-10-10)."""
    order = db.query(
        f"""
        SELECT j.url FROM jobs j
        WHERE {catalog.IS_AVAILABLE.format(job="j")} AND {AI_ELIGIBLE_JOB.format(job="j")}
        ORDER BY md5(j.url || %(seed)s)
        """,
        {"seed": seed},
    )
    drawn: list[Posting] = []
    for start in range(0, len(order), _SAMPLE_CHUNK):
        chunk = [row["url"] for row in order[start : start + _SAMPLE_CHUNK]]
        found = {
            posting["url"]: posting
            for posting in page_fetches.resolve(
                db.query(
                    f"""
                SELECT j.url, j.company, j.title, q.input_content, q.content_ref
                FROM jobs j
                {CONTENT_LATERAL.format(url="j.url", columns="input_content, content_ref")}
                WHERE j.url = ANY(%(urls)s) AND {verdict_reads.verified_open("j")}
                """,
                    {"urls": chunk, "clearance_check": clearance_check.enabled()},
                )
            )
        }
        drawn += [found[url] for url in chunk if url in found]
        if len(drawn) >= n:
            break
    return drawn[:n]


def result_usage(result: Any) -> dict[str, int | None]:
    """A batch result's token counts, as the experiment stores them. A count
    the result omits is zero, except cache_write_tokens, which stays None
    when the provider does not report it."""
    reported = result.usage or {}
    input_details = reported.get("input_tokens_details") or {}
    return {
        "input_tokens": reported.get("input_tokens", 0),
        "output_tokens": reported.get("output_tokens", 0),
        "cached_tokens": input_details.get("cached_tokens", 0) or 0,
        "cache_write_tokens": (
            input_details.get("cache_write_tokens")
            if "cache_write_tokens" in input_details
            else None
        ),
        "reasoning_tokens": (reported.get("output_tokens_details") or {}).get(
            "reasoning_tokens", 0
        ),
    }


def _filter_deployed(urls: list[str], params: Params) -> Deployed:
    """Production's verdicts for the same prompt, by its hash: a preset's are
    those of the people who adopted it unedited."""
    from core.filters import compute_filter_hash

    prompt = _filter_prompt(params)
    if prompt is None:
        return {}
    rows = db.query(
        verdict_reads.latest_per(
            "url", "url, status", "url = ANY(%s) AND check_type = 'custom' AND prompt_hash = %s"
        ),
        (urls, compute_filter_hash(*prompt)),
    )
    return {row["url"]: {"should_filter": row["status"] == "rejected"} for row in rows}


def _verify_deployed(urls: list[str], params: Params) -> Deployed:
    keys = {"closed": "is_closed", "clearance": "requires_clearance_or_restrictions"}
    return {
        url: {keys[check]: verdict.status == "rejected" for check, verdict in checks.items()}
        for url, checks in verdict_reads.latest_checks(urls).items()
    }


def _comp_deployed(urls: list[str], params: Params) -> Deployed:
    rows = db.query(
        "SELECT url, comp_min, comp_max, comp_period, comp_text FROM job_comp WHERE url = ANY(%s)",
        (urls,),
    )
    return {
        row["url"]: {
            "has_comp": row["comp_text"] is not None,
            "comp_min": row["comp_min"],
            "comp_max": row["comp_max"],
            "period": row["comp_period"],
        }
        for row in rows
    }


def _requirements_deployed(urls: list[str], params: Params) -> Deployed:
    # The stored row carries the scalar fields; skills live in their own
    # table and are compared between arms only.
    rows = db.query(
        "SELECT url, degree_min, degree_required, seniority, employment_type, clearance, "
        "yoe_min FROM job_requirements WHERE url = ANY(%s)",
        (urls,),
    )
    return {
        row["url"]: {
            "degree_min": row["degree_min"] or "",
            "degree_required": bool(row["degree_required"]),
            "seniority": row["seniority"] or "",
            "employment_type": row["employment_type"] or "",
            "clearance": row["clearance"] or "",
            "yoe_min": row["yoe_min"],
        }
        for row in rows
    }


def deployed_verdicts(purpose: str, urls: list[str], params: Params) -> Deployed:
    """What production decided, shaped for comparison by the named step."""
    step = steps().get(purpose)
    return step.load_deployed(urls, params) if step else {}


def _agreement(a: dict[str, Any], b: dict[str, Any]) -> dict[str, float]:
    """Per-field agreement between two answers. A list field scores by
    Jaccard overlap; anything else by equality."""
    agreement: dict[str, float] = {}
    # Only fields both sides carry: production's requirements row has no
    # skills, and a field one side never answered is not a disagreement.
    for name in a:
        if name not in b:
            continue
        left, right = a.get(name), b.get(name)
        if isinstance(left, list) or isinstance(right, list):
            left_set, right_set = set(left or []), set(right or [])
            agreement[name] = (
                1.0
                if not left_set and not right_set
                else len(left_set & right_set) / len(left_set | right_set)
            )
        else:
            agreement[name] = 1.0 if left == right else 0.0
    return agreement


def _accumulate_arm_rows(
    step: ExperimentStep, rows: list[dict[str, Any]]
) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, dict]]]:
    """(each arm's running totals, each arm's projected answers by url) from
    the collected rows."""
    by_arm: dict[str, dict[str, Any]] = {}
    fields_by_arm: dict[str, dict[str, dict]] = {}
    for row in rows:
        totals = by_arm.setdefault(
            row["arm"],
            {
                "n": 0,
                "ok": 0,
                "failed": 0,
                "cost_usd": 0.0,
                "known_cost_usd": 0.0,
                "unpriced_results": 0,
                "input_tokens": 0,
                "output_tokens": 0,
                "reasoning_tokens": 0,
            },
        )
        totals["n"] += 1
        usage = row["usage"] or {}
        totals["input_tokens"] += usage.get("input_tokens", 0)
        totals["output_tokens"] += usage.get("output_tokens", 0)
        totals["reasoning_tokens"] += usage.get("reasoning_tokens", 0)
        if row["cost_usd"] is None:
            totals["unpriced_results"] += 1
        else:
            totals["known_cost_usd"] += float(row["cost_usd"])
        if row["output"] is None:
            totals["failed"] += 1
        else:
            totals["ok"] += 1
            fields_by_arm.setdefault(row["arm"], {})[row["url"]] = step.project(row["output"])
    return by_arm, fields_by_arm


def _select_reference_arm(
    by_arm: dict[str, dict[str, Any]], params: Params
) -> tuple[str | None, str | None]:
    """(the arm others are scored against, why there is none). The run's
    named reference when it gives one, else the most expensive arm, which is
    only knowable when every result was priced."""
    explicit_reference = params.get("reference")
    incomplete_costs = any(totals["unpriced_results"] for totals in by_arm.values())
    reference = explicit_reference or (
        max(by_arm, key=lambda arm: by_arm[arm]["known_cost_usd"])
        if by_arm and not incomplete_costs
        else None
    )
    reference_reason = "cost_incomplete" if incomplete_costs and not explicit_reference else None
    return reference, reference_reason


def _mean_agreement(
    mine: dict[str, dict[str, Any]], other: dict[str, dict[str, Any]]
) -> dict[str, Any] | None:
    """Per-field agreement averaged over the postings both answered, with
    their count as n; None when they share no posting."""
    common = [url for url in mine if url in other]
    if not common:
        return None
    per_field: dict[str, float] = {}
    for url in common:
        for name, agreed in _agreement(mine[url], other[url]).items():
            per_field[name] = per_field.get(name, 0.0) + agreed
    return {
        "n": len(common),
        **{name: round(total / len(common), 3) for name, total in per_field.items()},
    }


def _finalize_arm_stats(
    arm_stats: dict[str, Any],
    mine: dict[str, dict[str, Any]],
    reference_fields: dict[str, dict[str, Any]],
    deployed: Deployed,
    purpose: str,
) -> None:
    """Turn an arm's running totals into its reported figures, in place."""
    n = arm_stats["n"] or 1
    known_cost = arm_stats["known_cost_usd"]
    arm_stats["cost_per_100_usd"] = (
        round(known_cost / n * 100, 4) if arm_stats["unpriced_results"] == 0 else None
    )
    arm_stats["known_cost_usd"] = round(known_cost, 4)
    arm_stats["cost_usd"] = None if arm_stats["unpriced_results"] else arm_stats["known_cost_usd"]
    arm_stats["input_per_request"] = round(arm_stats["input_tokens"] / n)
    arm_stats["output_per_request"] = round(arm_stats["output_tokens"] / n)
    arm_stats["reasoning_per_request"] = round(arm_stats["reasoning_tokens"] / n)
    arm_stats["agreement_with_reference"] = _mean_agreement(mine, reference_fields)
    arm_stats["agreement_with_deployed"] = _mean_agreement(mine, deployed)
    if purpose == "filter" and mine:
        arm_stats["pass_rate"] = round(
            sum(1 for fields in mine.values() if not fields.get("should_filter")) / len(mine), 3
        )


def score(purpose: str, params: Params, rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Score answers already collected: per arm cost, tokens, failures and
    agreement with the reference arm and with what production decided. Each
    row carries arm, url, output, usage, cost_usd and error."""
    step = steps()[purpose]
    by_arm, fields_by_arm = _accumulate_arm_rows(step, rows)
    urls = sorted({row["url"] for row in rows})
    deployed = deployed_verdicts(purpose, urls, params)
    reference, reference_reason = _select_reference_arm(by_arm, params)
    reference_fields = fields_by_arm.get(reference or "", {})
    for arm, arm_stats in by_arm.items():
        _finalize_arm_stats(
            arm_stats, fields_by_arm.get(arm, {}), reference_fields, deployed, purpose
        )
    skipped = params.get("skipped") or {}
    expected_arms = {
        arm_name(arm["model"], arm["effort"], arm.get("label")) for arm in params.get("arms", [])
    } - set(skipped)
    sampled = params.get("sampled")
    expected = sampled * len(expected_arms) if sampled is not None else None
    return {
        "reference": reference,
        "reference_reason": reference_reason,
        "arms": by_arm,
        "postings": len(urls),
        "expected_results": expected,
        "received_results": len(rows),
        "missing_results": max(0, expected - len(rows)) if expected is not None else None,
        "missing_arms": sorted(expected_arms - set(by_arm)),
    }
