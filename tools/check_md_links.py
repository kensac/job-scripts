"""Fail when a relative link in a tracked Markdown file points at nothing.

The documentation cross-references itself heavily (AGENTS.md routes to every
topic document), and a renamed or deleted file leaves links that still render
and lead nowhere. External links are not fetched: whether a site is up is not
a property of this repository. Links inside code spans and fenced blocks are
examples, not links, and are skipped.

    python3 tools/check_md_links.py

Standard library only, so CI's `gate` runs it before installing anything.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LINK = re.compile(r"(?<!!)\[[^\]]*\]\(\s*<?([^)\s>]+)>?(?:\s+\"[^\"]*\")?\s*\)")
FENCE = re.compile(r"^\s*(```|~~~)")
CODE_SPAN = re.compile(r"`[^`]*`")
EXTERNAL = ("http://", "https://", "mailto:", "#")


def tracked_markdown(root: Path) -> list[Path]:
    listed = subprocess.run(
        ["git", "ls-files", "-z", "--", "*.md"],  # noqa: S607
        cwd=root,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    return [root / name for name in listed.split("\0") if name]


def broken_links(path: Path, root: Path) -> list[str]:
    problems = []
    fenced = False
    for number, line in enumerate(path.read_text().splitlines(), start=1):
        if FENCE.match(line):
            fenced = not fenced
            continue
        if fenced:
            continue
        for target in LINK.findall(CODE_SPAN.sub("", line)):
            if target.startswith(EXTERNAL):
                continue
            relative = target.split("#", 1)[0]
            resolved = (
                (root / relative.lstrip("/"))
                if relative.startswith("/")
                else path.parent / relative
            )
            if not resolved.exists():
                problems.append(f"{path.relative_to(root)}:{number}: {target}")
    return problems


def main() -> int:
    problems = [problem for path in tracked_markdown(ROOT) for problem in broken_links(path, ROOT)]
    for problem in problems:
        print(f"broken link: {problem}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
