"""A release's notes (.github/workflows/release.yml).

    GH_TOKEN=... python tools/release_notes.py owner/repo v1.3.0

Compares the tag with the newest earlier release. The notes open with what
an instance owner must know before upgrading: the database migrations the
new release runs at start, and the settings added or removed in
example.env, which lists them. The changes follow, one line per
pull request, grouped by its changelog label with breaking changes first.

The changes come from history, not from GitHub's merged pull requests: the
merge queue lands a pull request by closing it, so GitHub counts only its
batch as merged. Every commit on main between the two tags ends with its
pull request's "(#N)", and that pull request's one changelog:* label files
it. A commit without a pull request, or a pull request without exactly one
changelog label, stops the release rather than going unmentioned.

The release is published as a draft, so a person reads these, fills in
anything a script cannot know, and publishes it.
"""

from __future__ import annotations

import argparse
import ast
import json
import re
import subprocess
import sys
from collections.abc import Callable

_RELEASE = re.compile(r"v(\d+)\.(\d+)\.(\d+)")
_SETTING = re.compile(r"^#?\s*([A-Z][A-Z0-9_]*)=", re.M)
# Releases before the two files merged listed every variable the code reads
# in .env.example too; a file missing at a ref is skipped.
SETTING_FILES = (".env.example", "example.env")
_PULL = re.compile(r"\(#(\d+)\)$")

# Headings of the changes, in order; changelog:skip is left out.
SECTIONS = (
    ("changelog:breaking-change", "Breaking changes"),
    ("changelog:feature", "Features"),
    ("changelog:enhancement", "Enhancements"),
    ("changelog:fix", "Fixes"),
    ("changelog:security", "Security"),
    ("changelog:docs", "Documentation"),
)
SKIP = "changelog:skip"
LABELS = {label for label, _ in SECTIONS} | {SKIP}


class Unfiled(Exception):
    """Commits the notes cannot place, one line each."""


def _git(*args: str) -> str:
    # git from PATH with arguments this module builds, as CI runs it.
    return subprocess.run(  # noqa: S603
        ["git", *args],  # noqa: S607
        check=True,
        capture_output=True,
        text=True,
    ).stdout


def _version(tag: str) -> tuple[int, int, int] | None:
    match = _RELEASE.fullmatch(tag)
    if match is None:
        return None
    major, minor, patch = match.groups()
    return int(major), int(minor), int(patch)


def previous_release(tag: str, tags: list[str]) -> str | None:
    """The newest release (not a prerelease) older than `tag`."""
    mine = _version(tag.split("-")[0])
    if mine is None:
        raise ValueError(f"{tag} is not vX.Y.Z")
    older = [(v, t) for t in tags if (v := _version(t)) is not None and v < mine]
    return max(older)[1] if older else None


def _settings(ref: str) -> set[str]:
    names: set[str] = set()
    for path in SETTING_FILES:
        try:
            names |= set(_SETTING.findall(_git("show", f"{ref}:{path}")))
        except subprocess.CalledProcessError:
            continue
    return names


def _migration_title(ref: str, path: str) -> str:
    doc = ast.get_docstring(ast.parse(_git("show", f"{ref}:{path}"))) or path
    return doc.splitlines()[0]


def changes(subjects: list[str], labels_of: Callable[[int], list[str]]) -> str:
    """The changes section for commit `subjects` (oldest first), each filed
    under its pull request's changelog label; Unfiled names every commit
    that cannot be."""
    filed: dict[str, list[str]] = {label: [] for label, _ in SECTIONS}
    problems: list[str] = []
    for subject in subjects:
        match = _PULL.search(subject)
        if match is None:
            problems.append(f"{subject!r} names no pull request")
            continue
        number = int(match.group(1))
        mine = [name for name in labels_of(number) if name.startswith("changelog:")]
        if len(mine) != 1 or mine[0] not in LABELS:
            found = ", ".join(mine) or "none"
            problems.append(f"#{number} needs exactly one changelog label (has {found})")
            continue
        if mine[0] != SKIP:
            filed[mine[0]].append(f"- {subject}")
    if problems:
        raise Unfiled("\n".join(problems))
    lines = ["## Changes"]
    for label, heading in SECTIONS:
        if filed[label]:
            lines += ["", f"### {heading}", "", *filed[label]]
    if len(lines) == 1:
        lines += ["", "None to describe."]
    return "\n".join(lines) + "\n"


def _labels_from_github(repo: str) -> Callable[[int], list[str]]:
    def labels_of(number: int) -> list[str]:
        raw = subprocess.run(  # noqa: S603
            ["gh", "api", f"repos/{repo}/issues/{number}", "--jq", "[.labels[].name]"],  # noqa: S607
            check=True,
            capture_output=True,
            text=True,
        ).stdout
        return json.loads(raw)

    return labels_of


def notes(
    tag: str, previous: str | None, migrations: list[str], added: set[str], removed: set[str]
) -> str:
    if previous is None:
        return "## Upgrade notes\n\nThe first release: nothing to upgrade from.\n"
    lines = [
        "## Upgrade notes",
        "",
        f"**Upgrade from:** any earlier release; compared here with {previous}. "
        "<!-- Edit if this release cannot be reached from every earlier one. -->",
        "",
        'Take a backup first (docs/self-hosting.md, "Backups"). The api and the '
        "worker run the migrations below when they start, and an earlier release "
        "cannot run on the database afterwards.",
        "",
        "**Database migrations:**" + ("" if migrations else " none."),
    ]
    lines += [f"- {m}" for m in migrations]
    lines += ["", "**Settings added:**" + ("" if added else " none.")]
    lines += [f"- `{name}`" for name in sorted(added)]
    lines += ["", "**Settings removed:**" + ("" if removed else " none.")]
    lines += [f"- `{name}`" for name in sorted(removed)]
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("repo", help="owner/name, for reading pull request labels")
    parser.add_argument("tag")
    args = parser.parse_args()
    previous = previous_release(args.tag, _git("tag", "--list", "v*").split())
    migrations: list[str] = []
    added: set[str] = set()
    removed: set[str] = set()
    if previous is not None:
        new = _git(
            "diff", "--name-only", "--diff-filter=A", previous, args.tag, "--", "alembic/versions"
        ).split()
        migrations = [_migration_title(args.tag, p) for p in sorted(new) if p.endswith(".py")]
        before, after = _settings(previous), _settings(args.tag)
        added, removed = after - before, before - after
    text = notes(args.tag, previous, migrations, added, removed)
    if previous is not None:
        subjects = _git(
            "log", "--first-parent", "--reverse", "--format=%s", f"{previous}..{args.tag}"
        ).splitlines()
        try:
            text += "\n" + changes(subjects, _labels_from_github(args.repo))
        except Unfiled as exc:
            print(f"Cannot file these changes:\n{exc}", file=sys.stderr)
            return 1
    print(text, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
