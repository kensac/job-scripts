"""The verdict of CI's required `check` job.

`check` is the single gate branch protection reads. It passes only when:

- `gate` succeeded and published a scope (tools/ci_scope.py) that parses;
- every job the scope needed succeeded;
- every job the scope did not need was skipped or succeeded.

A missing, empty or malformed scope fails, so a run whose classification
broke can never pass by having skipped everything.

    python3 tools/ci_verdict.py --scope '<gate output>' --needs '${{ toJSON(needs) }}' \
        --output "$GITHUB_OUTPUT"

Exits non-zero on failure. Writes `tests=true|false` to the output file so the
manifest check runs exactly when the test lanes did.
"""

from __future__ import annotations

import argparse
import json
import sys

# Which scope group each job of ci.yml belongs to. `gate` is always required.
JOBS = {"static": "python", "tests": "python", "extension": "extension"}


class VerdictError(ValueError):
    pass


def required_jobs(scope_text: str) -> dict[str, bool]:
    if not scope_text.strip():
        raise VerdictError("gate published no scope")
    try:
        scope = json.loads(scope_text)
    except json.JSONDecodeError as error:
        raise VerdictError(f"gate's scope is not JSON: {error}") from error
    if not isinstance(scope, dict):
        raise VerdictError("gate's scope is not an object")
    for group in set(JOBS.values()):
        if not isinstance(scope.get(group), bool):
            raise VerdictError(f"gate's scope has no boolean {group!r}")
    return {job: scope[group] for job, group in JOBS.items()}


def judge(scope_text: str, needs: dict) -> list[str]:
    """Every reason the run fails; an empty list is a pass."""
    problems = []
    gate = needs.get("gate", {}).get("result")
    if gate != "success":
        problems.append(f"gate: {gate}")
    try:
        required = required_jobs(scope_text)
    except VerdictError as error:
        return [*problems, str(error)]
    for job, needed in required.items():
        result = needs.get(job, {}).get("result")
        if needed and result != "success":
            problems.append(f"{job}: needed, {result}")
        elif not needed and result not in ("skipped", "success"):
            problems.append(f"{job}: not needed, but {result}")
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--scope", default="")
    parser.add_argument("--needs", default="{}")
    parser.add_argument("--output")
    args = parser.parse_args(argv)
    needs = json.loads(args.needs or "{}")
    problems = judge(args.scope, needs)
    for job in ("gate", *JOBS):
        print(f"{job}: {needs.get(job, {}).get('result')}")
    print(f"scope: {args.scope or '(none)'}")
    if args.output and not problems:
        with open(args.output, "a") as handle:
            handle.write(f"tests={'true' if required_jobs(args.scope)['tests'] else 'false'}\n")
    for problem in problems:
        print(f"::error::{problem}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
