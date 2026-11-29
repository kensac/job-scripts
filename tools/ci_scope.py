"""Decide which CI jobs a pull request needs from the paths it changes.

CI's `gate` job runs this on the pull request merged into main (`github.sha`
against its first parent), and every other job reads the answer. Two groups
can be skipped:

- `python`: `static` (types, import contract, migrations, the test manifest)
  and every test lane, the corpus included.
- `extension`: the extension's typecheck, build and tests.

`gate` itself (lint, format, the prose and link checks) and `scan` always
run. Anything this module cannot place, every dependency or lock file, every
workflow change, and every deletion or rename runs everything: a skipped job
must be one that provably had nothing to judge, never one we were unsure of.
A push to main or a dispatched run (the merge queue's batches) is never
scoped; `gate` does not call this for them.

    python3 tools/ci_scope.py < name-status   # `git diff --name-status --no-renames`

prints the scope as one line of JSON. Standard library only, so `gate` runs it
before installing anything.
"""

from __future__ import annotations

import json
import sys
from collections.abc import Iterable
from dataclasses import dataclass

PYTHON = "python"
EXTENSION = "extension"
GROUPS = (PYTHON, EXTENSION)
EVERYTHING = frozenset(GROUPS)
NOTHING: frozenset[str] = frozenset()


@dataclass(frozen=True)
class Rule:
    """Paths matching `exact`, starting with `prefix` or ending with `suffix`."""

    needs: frozenset[str]
    why: str
    exact: tuple[str, ...] = ()
    prefix: tuple[str, ...] = ()
    suffix: tuple[str, ...] = ()

    def matches(self, path: str) -> bool:
        return (
            path in self.exact
            or path.startswith(self.prefix or ("\0",))
            or path.endswith(self.suffix or ("\0",))
        )


# First match wins, so the narrow rules come before the broad ones.
RULES = (
    Rule(
        EVERYTHING,
        "dependencies, lock files and build configuration change what every job runs",
        exact=(
            "pyproject.toml",
            "uv.lock",
            "Makefile",
            "pyrightconfig.json",
            ".gitignore",
            "extension/package.json",
            "extension/package-lock.json",
        ),
    ),
    Rule(EVERYTHING, "workflow and CI configuration", prefix=(".github/",)),
    # tools/publish_recipes.py and tests/test_extension_recipe_tools.py read
    # the bundled recipes, so they belong to both sides.
    Rule(
        EVERYTHING,
        "the Python tests read the bundled recipes",
        prefix=("extension/adapters/recipes/",),
    ),
    # The extension's `npm test` also runs tests/extension/*.test.cjs.
    Rule(frozenset({EXTENSION}), "extension", prefix=("extension/", "tests/extension/")),
    Rule(NOTHING, "documentation", suffix=(".md",), prefix=("docs/",), exact=("LICENSE",)),
    Rule(
        frozenset({PYTHON}),
        "Python application, tests, migrations or tooling",
        prefix=("src/", "tests/", "alembic/", "tools/", "scripts/"),
        # tests/test_openapi_current.py reads openapi.json; tests/test_env_example.py
        # reads .env.example.
        exact=("alembic.ini", "openapi.json", ".env.example"),
    ),
)


@dataclass(frozen=True)
class Scope:
    needs: frozenset[str]
    reasons: tuple[str, ...]

    def to_json(self) -> str:
        return json.dumps(
            {group: group in self.needs for group in GROUPS} | {"reason": "; ".join(self.reasons)},
            sort_keys=True,
        )


def classify(changes: Iterable[tuple[str, str]]) -> Scope:
    """The groups a set of `(status, path)` changes needs, with the reasons."""
    needs: set[str] = set()
    reasons: list[str] = []
    seen = False
    for status, path in changes:
        seen = True
        if status.startswith(("D", "R", "C")):
            # A test may list a path (tests/test_tracked_files.py does), and a
            # deleted path is not something this table can see the users of.
            needs |= EVERYTHING
            reasons.append(f"{path}: deleted or renamed")
            continue
        rule = next((rule for rule in RULES if rule.matches(path)), None)
        if rule is None:
            needs |= EVERYTHING
            reasons.append(f"{path}: not classified, so everything runs")
            continue
        needs |= rule.needs
        if rule.needs == EVERYTHING:
            reasons.append(f"{path}: {rule.why}")
    if not seen:
        return Scope(EVERYTHING, ("no changed paths reported, so everything runs",))
    if not reasons:
        groups = ", ".join(sorted(needs)) or "documentation only"
        reasons.append(f"changes touch {groups}")
    return Scope(frozenset(needs), tuple(dict.fromkeys(reasons)))


def parse(name_status: str) -> list[tuple[str, str]]:
    """`git diff --name-status --no-renames` output as `(status, path)` pairs."""
    changes = []
    for line in name_status.splitlines():
        if not line.strip():
            continue
        status, _, path = line.partition("\t")
        if not path:
            raise ValueError(f"Unreadable diff line: {line!r}")
        changes.append((status, path))
    return changes


def main() -> int:
    print(classify(parse(sys.stdin.read())).to_json())
    return 0


if __name__ == "__main__":
    sys.exit(main())
