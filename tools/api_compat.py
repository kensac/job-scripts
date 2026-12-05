"""Fail on a change to openapi.json that breaks a client of the base revision.

    python -m tools.api_compat [--base REVISION] [--oasdiff oasdiff]

Compares the working tree's openapi.json with the one at `--base`, the rule
in docs/api-versioning.md: within a major version the contract only grows.
CI runs it on every pull request, and a pull request that breaks the
contract on purpose carries the `changelog:breaking-change` label, which
lets it through and puts it at the top of the release notes.

Exit 0: nothing breaks. Exit 1: something breaks, listed above it. Exit 2:
the check could not run (no base, a schema that does not parse, oasdiff
failing), which no label excuses.

Two checks:

- oasdiff's breaking-change rules at error level, with one rule lowered:
  a response enum gaining a value. Recipes, statuses and kinds gain values
  routinely, so a client must tolerate a value it does not know
  (docs/api-versioning.md), and the change is not breaking.
- Removing a deprecated operation. oasdiff sanctions that once the
  operation's `x-sunset` has passed, or when it has none, and reports
  nothing; but a removal is breaking all the same and lands only in a major
  release, so it needs the label too.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCHEMA = "openapi.json"

# oasdiff rule id and the level it is held to here, one per line.
SEVERITY_LEVELS = "response-property-enum-value-added info\n"

_METHODS = ("get", "put", "post", "delete", "options", "head", "patch", "trace")


def removed_deprecated(base: dict, head: dict) -> list[str]:
    """Each deprecated operation of `base` that `head` no longer has, as
    `METHOD /path`. One removed before its sunset is an oasdiff error as
    well; naming it twice costs nothing, and reading the sunset here would
    mean parsing every form oasdiff accepts."""
    found = []
    for path, operations in base.get("paths", {}).items():
        kept = head.get("paths", {}).get(path, {})
        for method in _METHODS:
            operation = operations.get(method)
            if isinstance(operation, dict) and operation.get("deprecated") and method not in kept:
                found.append(f"{method.upper()} {path}")
    return found


def _base_schema(ref: str) -> str:
    # git from PATH, with a revision the person or CI named: a developer tool.
    return subprocess.run(  # noqa: S603
        ["git", "show", f"{ref}:{SCHEMA}"],  # noqa: S607
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
    ).stdout


class _CannotRun(Exception):
    pass


def _compare(base_ref: str, oasdiff: str, output_format: str) -> bool:
    """True when something breaks. Raises _CannotRun when it cannot tell."""
    try:
        base_text = _base_schema(base_ref)
    except subprocess.CalledProcessError as exc:
        raise _CannotRun(f"no {SCHEMA} at {base_ref}: {exc.stderr.strip()}") from exc
    head_path = ROOT / SCHEMA
    try:
        removed = removed_deprecated(json.loads(base_text), json.loads(head_path.read_text()))
    except ValueError as exc:
        raise _CannotRun(f"a schema does not parse: {exc}") from exc
    with tempfile.TemporaryDirectory() as scratch:
        base_path = Path(scratch) / "base.json"
        base_path.write_text(base_text)
        levels = Path(scratch) / "levels.txt"
        levels.write_text(SEVERITY_LEVELS)
        command = [
            oasdiff,
            "breaking",
            str(base_path),
            str(head_path),
            "--fail-on",
            "ERR",
            "--severity-levels",
            str(levels),
            "--format",
            output_format,
        ]
        try:
            # Its exit code is the verdict, read below, so it is not checked.
            result = subprocess.run(command, check=False)  # noqa: S603
        except OSError as exc:
            raise _CannotRun(f"cannot run {oasdiff}: {exc}") from exc
    # oasdiff exits 1 for a change at --fail-on, and 100 and up for its own
    # failures (a spec it cannot load, a levels file it cannot read).
    if result.returncode not in (0, 1):
        raise _CannotRun(f"oasdiff failed (exit {result.returncode})")
    for line in removed:
        print(f"deprecated, and removed: a breaking change all the same: {line}")
    return result.returncode == 1 or bool(removed)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--base", required=True, help="git revision to compare against")
    parser.add_argument("--oasdiff", default="oasdiff", help="the oasdiff binary")
    parser.add_argument("--format", default="text", help="oasdiff output format")
    args = parser.parse_args(argv)
    try:
        return 1 if _compare(args.base, args.oasdiff, args.format) else 0
    except _CannotRun as exc:
        print(f"api_compat: {exc}", file=sys.stderr)
        return 2
    except Exception:
        # Python's own exit on a traceback is 1, which reads as "breaking"
        # and which the label would excuse. A bug here is a check not run.
        traceback.print_exc()
        return 2


if __name__ == "__main__":
    sys.exit(main())
