"""Every action a workflow runs from another repository is pinned by commit.

A tag can be moved to other code after it was reviewed; a commit cannot. The
version comment beside the commit is what Renovate reads to propose the next
release, so a pin without one would silently stop being updated. This checks
the form only; that the comment names the commit's release is Renovate's to
keep when it moves the pin.
"""

from __future__ import annotations

import re
from pathlib import Path

WORKFLOWS = Path(__file__).absolute().parents[1] / ".github" / "workflows"

USES = re.compile(r"^\s*(?:-\s+)?uses:\s*(\S+)(.*)$")
PINNED = re.compile(r"^[\w.-]+/[\w./-]+@[0-9a-f]{40}$")
VERSION_COMMENT = re.compile(r"^\s*#\s*v\d+\.\d+\.\d+\s*$")


def test_every_third_party_action_is_pinned_by_commit_with_its_version():
    files = sorted(WORKFLOWS.glob("*.y*ml"))
    assert files  # the scan itself works
    unpinned = []
    for path in files:
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            match = USES.match(line)
            if not match or match.group(1).startswith("./"):
                continue
            ref, rest = match.groups()
            if not PINNED.match(ref) or not VERSION_COMMENT.match(rest):
                unpinned.append(f"{path.name}:{number}: {line.strip()}")
    assert not unpinned, (
        "Pin each action to a full commit SHA with its release in a comment,"
        " e.g. `uses: owner/repo@<40-hex sha> # v1.2.3`:\n" + "\n".join(unpinned)
    )
