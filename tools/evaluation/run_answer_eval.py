"""Evaluate drafted application answers from a checkout: draw real questions
from a person's forms, draft them through the production request, and judge
the answers against the written rubric in tools.evaluation.answer_eval.

    cases  draws the questions once and freezes them, postings included, in
           --out/cases.jsonl, so every later run answers the same thing.
    run    drafts every case with each arm (model@effort) through
           api.apply.drafting.writer and draft_input, the functions the sweep
           and the button build requests with. A run on a branch measures the
           branch's request; run main and the branch with different --label.
    judge  scores the answers of one or more runs together, one judge request
           per answer, and writes judgements.jsonl, summary.json and report.md
           (every question with each arm's answer and verdict side by side).

The database is only read, under a read-only session. Answers, usage and cost
go to files; nothing is written to any database, so spend from this tool is in
its files and the provider's account, not in model_calls. Without --submit
nothing is sent: run and judge print what they would send and the most it can
cost. See docs/agents/observability.md, "Measuring the answers".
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

JUDGE_MAX_OUTPUT_TOKENS = 2000

_BACKGROUND_HELP = (
    "a JSON list of background entries (kind, title, url, period, body) to draft and judge "
    "with in place of the person's stored ones, to measure write-ups before they are saved"
)


def _rules(choice: str | None) -> str | None:
    from api.apply import drafting

    if choice is None:
        return None
    if choice == "default":
        return drafting.DEFAULT_INSTRUCTIONS
    return Path(choice).read_text()


def _entries(path: Path | None) -> list[Any] | None:
    from api.apply import background

    if path is None:
        return None
    return [background.BackgroundEntryIn.model_validate(e) for e in json.loads(path.read_text())]


def _arm(text: str) -> tuple[str, str]:
    model, sep, effort = text.rpartition("@")
    if not sep or not model or not effort:
        raise argparse.ArgumentTypeError("an arm is model@effort")
    return model, effort


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    with path.open() as f:
        return [json.loads(line) for line in f if line.strip()]


def _write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    with path.open("w") as f:
        for r in rows:
            f.write(json.dumps(r) + "\n")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    cases = sub.add_parser("cases", help="draw and freeze the questions")
    cases.add_argument("--user", type=int, required=True)
    cases.add_argument("--sample", type=int, default=30)
    cases.add_argument("--seed", required=True)
    cases.add_argument("--days", type=int, default=30, help="questions from forms this recent")
    cases.add_argument("--out", type=Path, required=True)
    cases.add_argument(
        "--labelled",
        action="store_true",
        help="only drafts the person approved or corrected, each case carrying its label",
    )
    run = sub.add_parser("run", help="draft every case with each arm")
    run.add_argument("--cases", type=Path, required=True, help="a directory `cases` wrote")
    run.add_argument("--arm", action="append", type=_arm, required=True, help="model@effort")
    run.add_argument("--label", required=True, help="names this checkout, e.g. main or a branch")
    run.add_argument("--out", type=Path, required=True)
    run.add_argument("--submit", action="store_true", help="send the requests (spends money)")
    run.add_argument("--max-usd", type=float, default=0.5)
    run.add_argument("--background", type=Path, help=_BACKGROUND_HELP)
    run.add_argument(
        "--rules",
        help="draft under these rules in place of the configured ones: a file, or 'default' "
        "for the built-in text, to measure a wording before it is saved",
    )
    judge = sub.add_parser("judge", help="judge the answers of one or more runs")
    judge.add_argument("runs", nargs="+", type=Path)
    judge.add_argument("--cases", type=Path, required=True)
    judge.add_argument("--judge", type=_arm, required=True, help="model@effort")
    judge.add_argument("--out", type=Path, required=True)
    judge.add_argument("--submit", action="store_true")
    judge.add_argument("--max-usd", type=float, default=3.0)
    judge.add_argument("--background", type=Path, help=_BACKGROUND_HELP)
    args = parser.parse_args(argv)
    if args.command == "cases":
        return _cases(args)
    if args.command == "run":
        return asyncio.run(_run(args))
    return asyncio.run(_judge(args))


def _cases(args: argparse.Namespace) -> int:
    from tools.evaluation import answer_eval

    if not 1 <= args.sample <= 200:
        print("sample is 1 to 200 questions", file=sys.stderr)
        return 2
    draw = answer_eval.labelled_cases if args.labelled else answer_eval.sample_cases
    rows = draw(args.user, args.sample, args.seed, args.days)
    if not rows:
        print("no questions with posting text to draw", file=sys.stderr)
        return 2
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "meta.json").write_text(
        json.dumps(
            {
                "user_id": args.user,
                "seed": args.seed,
                "days": args.days,
                "n": len(rows),
                "labelled": args.labelled,
            }
        )
    )
    _write_jsonl(args.out / "cases.jsonl", rows)
    print(json.dumps({"cases": len(rows), "out": str(args.out)}))
    return 0


def _bound(model: str, texts: list[str], max_output_tokens: int) -> float | None:
    from core import pricing
    from core.batch.specs import BATCH_CHARS_PER_TOKEN

    total = 0.0
    for text in texts:
        cost = pricing.estimate_cost_usd(
            model, len(text) // BATCH_CHARS_PER_TOKEN, max_output_tokens, batched=True
        )
        if cost is None:
            return None
        total += float(cost)
    return total


def _priced(model: str, res: Any) -> tuple[dict[str, Any], float | None]:
    from tools.evaluation import experiments

    from core import pricing

    usage = experiments.result_usage(res)
    cost = pricing.estimate_cost_usd(
        model,
        usage["input_tokens"],
        usage["output_tokens"],
        cached_tokens=usage["cached_tokens"],
        cache_write_tokens=usage["cache_write_tokens"],
        batched=True,
    )
    return usage, float(cost) if cost is not None else None


async def _run(args: argparse.Namespace) -> int:
    from tools.evaluation import experiments

    from api.apply import drafting
    from core.batch.dispatch import run_responses_batch
    from core.batch.specs import structured_response_spec
    from core.shapes import APPLICATION_TASK

    meta = json.loads((args.cases / "meta.json").read_text())
    cases = _read_jsonl(args.cases / "cases.jsonl")
    arms = [(m, e) for m, e in args.arm]
    refused = {f"{m}@{e}": why for m, e in arms if (why := experiments.arm_refusal(m, e))}
    if refused:
        print(json.dumps({"arms_cannot_run": refused}), file=sys.stderr)
        return 2
    w = drafting.writer(meta["user_id"], None, _entries(args.background), _rules(args.rules))
    if w is None:
        print("the person has no resume to draft from", file=sys.stderr)
        return 2
    inputs = {c["case_id"]: drafting.draft_input(c) for c in cases}
    texts = [w.instructions + i for i in inputs.values()]
    cap = APPLICATION_TASK.max_output_tokens
    bounds = {f"{m}@{e}": _bound(m, texts, cap) for m, e in arms}
    if any(b is None for b in bounds.values()):
        print(f"an arm has no published price: {bounds}", file=sys.stderr)
        return 2
    bound = sum(b or 0.0 for b in bounds.values())
    lengths = [len(t) for t in texts]
    print(
        json.dumps(
            {
                "label": args.label,
                "arms": list(bounds),
                "cases": len(cases),
                "instructions_chars": len(w.instructions),
                "request_chars": {
                    "min": min(lengths),
                    "median": int(statistics.median(lengths)),
                    "max": max(lengths),
                },
                "max_output_tokens": cap,
                "max_cost_usd": round(bound, 4),
            },
            indent=2,
        )
    )
    if not args.submit:
        return 0
    if bound > args.max_usd:
        print(f"bound ${bound:.4f} exceeds --max-usd {args.max_usd}", file=sys.stderr)
        return 2
    specs = [
        structured_response_spec(cid, w.instructions, text, drafting.Draft)
        for cid, text in inputs.items()
    ]
    answered = await asyncio.gather(*(run_responses_batch(specs, m, e, cap) for m, e in arms))
    results = []
    for (model, effort), by_id in zip(arms, answered, strict=True):
        for cid, res in by_id.items():
            usage, cost = _priced(model, res)
            answer, error = None, res.error
            if res.text and not res.error:
                try:
                    answer = drafting.answer_text(drafting.Draft.model_validate_json(res.text))
                except ValueError as e:
                    error = f"unparsable: {str(e)[:200]}"
            results.append(
                {
                    "arm": f"{args.label}:{model}@{effort}",
                    "case_id": cid,
                    "answer": answer,
                    "usage": usage,
                    "cost_usd": cost,
                    "error": error,
                }
            )
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "run.json").write_text(
        json.dumps(
            {
                "label": args.label,
                "arms": list(bounds),
                "cases": str(args.cases),
                "background": str(args.background) if args.background else "stored",
                "rules": args.rules or "configured",
            }
        )
    )
    # The request as sent, to read when an answer surprises: the
    # instructions once, and each case's input.
    (args.out / "instructions.txt").write_text(w.instructions)
    _write_jsonl(args.out / "inputs.jsonl", [{"case_id": k, "input": v} for k, v in inputs.items()])
    _write_jsonl(args.out / "results.jsonl", results)
    print(json.dumps({"results": len(results), "out": str(args.out)}))
    return 0


async def _judge(args: argparse.Namespace) -> int:
    from tools.evaluation import answer_eval, experiments

    from api.apply import drafting
    from core.batch.dispatch import run_responses_batch
    from core.batch.specs import structured_response_spec

    model, effort = args.judge
    if why := experiments.arm_refusal(model, effort):
        print(why, file=sys.stderr)
        return 2
    meta = json.loads((args.cases / "meta.json").read_text())
    cases = {c["case_id"]: c for c in _read_jsonl(args.cases / "cases.jsonl")}
    results = [r for d in args.runs for r in _read_jsonl(d / "results.jsonl")]
    w = drafting.writer(meta["user_id"], None, _entries(args.background))
    if w is None:
        print("the person has no resume to judge against", file=sys.stderr)
        return 2
    evidence = drafting.candidate_section(w.candidate)
    requests = {
        f"{i}": (r, answer_eval.judge_input(cases[r["case_id"]], evidence, r.get("answer") or ""))
        for i, r in enumerate(results)
        if r["case_id"] in cases and not r.get("error")
    }
    bound = _bound(
        model,
        [answer_eval.RUBRIC + text for _, text in requests.values()],
        JUDGE_MAX_OUTPUT_TOKENS,
    )
    if bound is None:
        print(f"{model} has no published price", file=sys.stderr)
        return 2
    print(
        json.dumps(
            {
                "judge": f"{model}@{effort}",
                "answers": len(requests),
                "max_cost_usd": round(bound, 4),
            }
        )
    )
    if not args.submit:
        return 0
    if bound > args.max_usd:
        print(f"bound ${bound:.4f} exceeds --max-usd {args.max_usd}", file=sys.stderr)
        return 2
    specs = [
        structured_response_spec(rid, answer_eval.RUBRIC, text, answer_eval.Judgement)
        for rid, (_, text) in requests.items()
    ]
    by_id = await run_responses_batch(specs, model, effort, JUDGE_MAX_OUTPUT_TOKENS)
    judgements: dict[tuple[str, str], dict[str, Any]] = {}
    rows = []
    for rid, (result, _) in requests.items():
        res = by_id.get(rid)
        verdict, error = None, getattr(res, "error", "missing")
        if res is not None and res.text and not res.error:
            try:
                verdict = answer_eval.Judgement.model_validate_json(res.text).model_dump()
            except ValueError as e:
                error = f"unparsable: {str(e)[:200]}"
        _, cost = _priced(model, res) if res is not None else ({}, None)
        rows.append(
            {
                "arm": result["arm"],
                "case_id": result["case_id"],
                "judgement": verdict,
                "cost_usd": cost,
                "error": error,
            }
        )
        if verdict is not None:
            judgements[(result["arm"], result["case_id"])] = verdict
    args.out.mkdir(parents=True, exist_ok=True)
    _write_jsonl(args.out / "judgements.jsonl", rows)
    summary = answer_eval.summarize(results, judgements)
    (args.out / "summary.json").write_text(json.dumps(summary, indent=2))
    (args.out / "report.md").write_text(_report(cases, results, judgements, summary))
    print(json.dumps(summary, indent=2))
    return 0


def _report(
    cases: dict[str, dict[str, Any]],
    results: list[dict[str, Any]],
    judgements: dict[tuple[str, str], dict[str, Any]],
    summary: dict[str, Any],
) -> str:
    lines = ["# Answer evaluation", "", "```json", json.dumps(summary, indent=2), "```", ""]
    arms = sorted({r["arm"] for r in results})
    by_key = {(r["arm"], r["case_id"]): r for r in results}
    for cid, case in cases.items():
        lines += [f"## {case['company']}: {case['question']}", ""]
        for arm in arms:
            r = by_key.get((arm, cid))
            if r is None:
                continue
            j = judgements.get((arm, cid))
            verdict = (
                f"overall {j['overall']}, grounded {j['grounded']}, specific {j['specific']}, "
                f"advance {j['advance']}, empty_ok {j['empty_ok']}: {j['note']}"
                + (f" Unsupported: {j['unsupported_claims']}" if j["unsupported_claims"] else "")
                if j
                else "not judged"
            )
            answer = (r.get("answer") or "").strip() or "(empty)"
            lines += [f"**{arm}**", "", f"> {answer}", "", f"_{verdict}_", ""]
    return "\n".join(lines)


if __name__ == "__main__":
    # Before the pool is imported: this tool never writes, so a mistake in it
    # cannot write either, wherever DATABASE_URL points.
    os.environ["PGOPTIONS"] = (
        os.environ.get("PGOPTIONS", "")
        + " -c default_transaction_read_only=on -c statement_timeout=300s"
        + " -c application_name=run_answer_eval"
    )
    raise SystemExit(main())
