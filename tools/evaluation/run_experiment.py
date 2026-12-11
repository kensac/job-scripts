"""Measure one AI step across models and efforts from a checkout, without the
fleet: the agent's way to run an experiment.

Requests are built by the step declarations in `tools.evaluation.experiments`, which use
the production recipes and input caps, so a run on a branch measures the
branch's prompt and a run on main measures main's. The database is only read
(the sample and what production decided), so this can point at production.
Answers, usage and cost go to files in --out; nothing is written to any
database. Without --submit nothing is sent: the run prints the requests it
would make and what they would cost at most. See docs/agents/observability.md.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import statistics
import sys
from pathlib import Path
from typing import Any


def _arm(text: str) -> tuple[str, str]:
    """An --arm value, model@effort, as (model, effort)."""
    model, sep, effort = text.rpartition("@")
    if not sep or not model or not effort:
        raise argparse.ArgumentTypeError("an arm is model@effort")
    return model, effort


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run", help="sample, build requests, and (with --submit) send them")
    run.add_argument("--step", required=True, help="filter, verify, comp or requirements")
    run.add_argument("--arm", action="append", type=_arm, required=True, help="model@effort")
    run.add_argument("--sample", type=int, default=100)
    run.add_argument("--seed", required=True, help="the same seed draws the same postings")
    run.add_argument("--filter-id", type=int, help="the filter step's user_filters id")
    run.add_argument(
        "--preset", help="the filter step's search preset key (core.search_presets), not a filter"
    )
    run.add_argument("--reference", help="arm every other arm is scored against")
    run.add_argument("--label", help="names this checkout, e.g. main or the branch")
    run.add_argument("--out", type=Path, required=True)
    run.add_argument("--submit", action="store_true", help="send the requests (spends money)")
    run.add_argument(
        "--max-usd", type=float, default=0.5, help="refuse a run whose bound exceeds this"
    )
    score = sub.add_parser("score", help="score one or more finished runs together")
    score.add_argument("runs", nargs="+", type=Path)
    score.add_argument("--reference")
    args = parser.parse_args(argv)
    if args.command == "score":
        summary = _score(args.runs, args.reference)
        print(json.dumps(summary, indent=2, default=str))
        return 0
    if not 1 <= args.sample <= 2000 or len(args.arm) > 16:
        parser.error("sample is 1 to 2000 postings and at most 16 arms")
    return asyncio.run(_run(args))


def _bound_cost(
    arms: list[tuple[str, str]],
    instructions: str,
    inputs: dict[str, str],
    max_output_tokens: int,
) -> tuple[float | None, str | None]:
    """Upper-bound batch cost assuming full output caps and the batch token estimate."""
    from core import pricing
    from core.batch.specs import BATCH_CHARS_PER_TOKEN

    bound = 0.0
    for model, _ in arms:
        for text in inputs.values():
            cost = pricing.estimate_cost_usd(
                model,
                (len(instructions) + len(text)) // BATCH_CHARS_PER_TOKEN,
                max_output_tokens,
                batched=True,
            )
            if cost is None:
                return None, model
            bound += float(cost)
    return bound, None


def _collect_arm_results(
    step: Any,
    arms: list[tuple[str, str]],
    answered: list[dict[str, Any]],
    label: str | None,
) -> list[dict[str, Any]]:
    """One result row per (arm, posting): the parsed answer or why there is
    none, the usage, and its priced cost."""
    from tools.evaluation import experiments as exp

    from core import pricing

    results = []
    for (model, effort), by_url in zip(arms, answered, strict=True):
        arm = exp.arm_name(model, effort, label)
        for url, result in by_url.items():
            usage = exp.result_usage(result)
            cost = pricing.estimate_cost_usd(
                model,
                usage["input_tokens"],
                usage["output_tokens"],
                cached_tokens=usage["cached_tokens"],
                cache_write_tokens=usage["cache_write_tokens"],
                batched=True,
            )
            output, error = None, result.error
            if result.text and not result.error:
                try:
                    output = step.answer_model.model_validate_json(result.text).model_dump(
                        mode="json"
                    )
                except ValueError as exc:
                    error = f"unparsable: {str(exc)[:200]}"
            results.append(
                {
                    "arm": arm,
                    "url": url,
                    "output": output,
                    "usage": usage,
                    "cost_usd": float(cost) if cost is not None else None,
                    "error": error,
                }
            )
    return results


def _write_run_artifacts(
    out_dir: Path,
    step_name: str,
    params: dict[str, Any],
    results: list[dict[str, Any]],
    reference: str | None,
) -> dict[str, Any]:
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "run.json").write_text(json.dumps({"purpose": step_name, "params": params}))
    with (out_dir / "results.jsonl").open("w") as f:
        for result in results:
            f.write(json.dumps(result) + "\n")
    summary = _score([out_dir], reference)
    (out_dir / "summary.json").write_text(json.dumps(summary, indent=2, default=str))
    return summary


async def _run(args: argparse.Namespace) -> int:
    from tools.evaluation import experiments as exp

    from core.batch.dispatch import run_responses_batch
    from core.batch.specs import structured_response_spec

    step = exp.steps().get(args.step)
    if step is None:
        print(f"measurable steps: {sorted(exp.steps())}", file=sys.stderr)
        return 2
    arms = list(args.arm)
    skipped = {
        exp.arm_name(model, effort): why
        for model, effort in arms
        if (why := exp.arm_refusal(model, effort))
    }
    arms = [(model, effort) for model, effort in arms if exp.arm_name(model, effort) not in skipped]
    if not arms:
        print(json.dumps({"no_arm_can_run": skipped}), file=sys.stderr)
        return 2
    params: dict[str, Any] = {
        "sample": args.sample,
        "seed": args.seed,
        "arms": [{"model": model, "effort": effort, "label": args.label} for model, effort in arms],
        "filter_id": args.filter_id,
        "preset": args.preset,
        "reference": args.reference,
        "skipped": skipped,
    }
    instructions = step.instructions(params)
    postings = exp.sample(args.sample, args.seed)
    if not postings:
        print("no eligible postings to sample", file=sys.stderr)
        return 2
    params["sampled"] = len(postings)
    inputs = {posting["url"]: step.build_input(posting) for posting in postings}
    lengths = [len(text) for text in inputs.values()]
    bound, unpriced_model = _bound_cost(arms, instructions, inputs, step.max_output_tokens)
    if bound is None:
        print(f"{unpriced_model} has no published price; spend cannot be bounded", file=sys.stderr)
        return 2
    plan = {
        "step": args.step,
        "arms": [exp.arm_name(model, effort, args.label) for model, effort in arms],
        "skipped": skipped,
        "postings": len(postings),
        "requests": len(postings) * len(arms),
        # Check input_chars before submitting to catch truncated or header-only inputs.
        "input_chars": {
            "min": min(lengths),
            "median": int(statistics.median(lengths)),
            "max": max(lengths),
        },
        "max_cost_usd": round(bound, 4),
    }
    print(json.dumps(plan, indent=2))
    if not args.submit:
        return 0
    if bound > args.max_usd:
        print(f"bound ${bound:.4f} exceeds --max-usd {args.max_usd}", file=sys.stderr)
        return 2

    specs = [
        structured_response_spec(url, instructions, text, step.answer_model)
        for url, text in inputs.items()
    ]
    answered = await asyncio.gather(
        *(
            run_responses_batch(specs, model, effort, step.max_output_tokens)
            for model, effort in arms
        )
    )
    results = _collect_arm_results(step, arms, answered, args.label)
    summary = _write_run_artifacts(args.out, args.step, params, results, args.reference)
    print(json.dumps(summary, indent=2, default=str))
    return 0


def _score(runs: list[Path], reference: str | None) -> dict[str, Any]:
    """Score runs together: the same seed and sample on main and on a branch
    is the before and after of a prompt change."""
    from tools.evaluation import experiments as exp

    loaded = [json.loads((run_dir / "run.json").read_text()) for run_dir in runs]
    purposes = {run["purpose"] for run in loaded}
    if len(purposes) != 1:
        raise SystemExit(f"runs measure different steps: {sorted(purposes)}")
    sampled = {run["params"]["sampled"] for run in loaded}
    params = {
        **loaded[0]["params"],
        "arms": [arm for run in loaded for arm in run["params"]["arms"]],
        "skipped": {arm: why for run in loaded for arm, why in run["params"]["skipped"].items()},
        "sampled": sampled.pop() if len(sampled) == 1 else None,
        "reference": reference or loaded[0]["params"].get("reference"),
    }
    rows = [json.loads(line) for run_dir in runs for line in (run_dir / "results.jsonl").open()]
    return exp.score(purposes.pop(), params, rows)


if __name__ == "__main__":
    # Before the pool is imported: this tool never writes, so a mistake in it
    # cannot write either, wherever DATABASE_URL points.
    os.environ["PGOPTIONS"] = (
        os.environ.get("PGOPTIONS", "")
        + " -c default_transaction_read_only=on -c statement_timeout=300s"
        + " -c application_name=run_experiment"
    )
    raise SystemExit(main())
