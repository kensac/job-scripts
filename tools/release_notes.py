"""The upgrade notes that open a release's notes (.github/workflows/release.yml).

    python tools/release_notes.py v1.3.0

Compares the tag with the newest earlier release and states what an
instance owner must know before upgrading: the database migrations the new
release runs at start, and the settings added or removed in the two files
that list them (.env.example for every variable the code reads, example.env
for the compose install). The release is published as a draft, so a person
reads these, fills in anything a script cannot know, and publishes it.
"""

from __future__ import annotations

import argparse
import ast
import re
import subprocess

_RELEASE = re.compile(r"v(\d+)\.(\d+)\.(\d+)")
_SETTING = re.compile(r"^#?\s*([A-Z][A-Z0-9_]*)=", re.M)
SETTING_FILES = (".env.example", "example.env")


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
    print(notes(args.tag, previous, migrations, added, removed), end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
