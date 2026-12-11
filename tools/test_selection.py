"""How narrow the affected-test selection is for a range of commits.

    uv run --frozen python -m tools.test_selection BASE..HEAD [--per-file] [--list]

Prints how many test targets the files changed in BASE..HEAD select, out of
all of them, and how many modules under `src/` every test depends on through
tests/conftest.py, a change to any of which selects them all. The selection is
read from the build graph of this checkout, whatever revision it is at, so
the same range read from two checkouts compares two graphs: run it on main,
and again on a branch that moves an import, to see what the branch buys.
It regenerates the BUILD files first, so the graph is the code's.

A test is selected when it depends on a changed file, through imports or
through the files it declares it reads (docs/agents/build-graph.md). A file
no target reads selects nothing. A file
the range deleted cannot be named in this checkout's graph, so it selects
nothing here.
"""

from __future__ import annotations

import argparse
import subprocess
from pathlib import Path

from tools.bazel_targets import ROOT

TESTS = 'kind(".*_test", {})'


def run(*args: str) -> str:
    # Fixed commands; the only argument from outside is the range, read by git.
    return subprocess.run(  # noqa: S603
        args, cwd=ROOT, check=True, capture_output=True, text=True
    ).stdout


def changed_files(revisions: str) -> list[str]:
    """Files added or modified between the merge base of BASE and HEAD, and HEAD."""
    base, head = revisions.split("..")
    names = run("git", "diff", "--name-only", "--diff-filter=d", f"{base}...{head}").split()
    return [name for name in names if (ROOT / name).is_file()]


def file_label(name: str) -> str:
    """The Bazel label of a file: its nearest directory with a BUILD file."""
    package = Path(name).parent
    while package != Path(".") and not (ROOT / package / "BUILD.bazel").exists():
        package = package.parent
    prefix = "" if package == Path(".") else package.as_posix()
    return f"//{prefix}:{Path(name).relative_to(prefix).as_posix()}"


def query(expression: str) -> list[str]:
    return run("bazel", "query", "--output=label", expression).split()


def read_by_a_target() -> set[str]:
    """The labels of every file some target reads."""
    return set(query('kind("source file", deps(//...))'))


def selected_by(files: list[str], known: set[str]) -> list[str]:
    """The test targets that depend on any of the files.

    A file no target reads (`pyproject.toml`, a README) has no label Bazel
    can name, and selects nothing.
    """
    labels = " ".join(label for name in files if (label := file_label(name)) in known)
    if not labels:
        return []
    return query(TESTS.format(f"rdeps(//..., set({labels}))"))


def every_test_reaches() -> tuple[int, int]:
    """(modules under src/ that conftest reaches, modules under src/).

    pytest loads conftest for every test, so a change to any of these selects
    every Python test.
    """
    src = query("kind(py_library, //src:*)")
    reached = query("kind(py_library, deps(//tests:conftest)) intersect //src:*")
    return len(reached), len(src)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="How narrow the affected-test selection is for a range of commits."
    )
    parser.add_argument("revisions", help="BASE..HEAD, as git diff reads it with three dots")
    parser.add_argument("--list", action="store_true", help="print the selected test targets")
    parser.add_argument(
        "--per-file", action="store_true", help="print how many targets each file selects alone"
    )
    args = parser.parse_args()

    run("uv", "run", "--frozen", "python", "-m", "tools.bazel_targets")
    files = changed_files(args.revisions)
    known = read_by_a_target()
    selected = selected_by(files, known)
    total = query(TESTS.format("//..."))
    reached, modules = every_test_reaches()

    print(f"changed files: {len(files)}")
    print(f"selected test targets: {len(selected)} of {len(total)}")
    print(f"src modules every test depends on, through conftest: {reached} of {modules}")
    if args.per_file:
        for name in files:
            print(f"  {len(selected_by([name], known)):4d}  {name}")
    if args.list:
        print("\n".join(selected))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
