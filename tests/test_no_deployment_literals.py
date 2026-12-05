"""The code names no deployment.

Job Scripts is a product any instance runs; one deployment's domain, identity
provider objects or people are that deployment's configuration, not values
in the code (#1836). This scans the tracked files that build and run the
application for the values one deployment has left in it before, the way
`tests/test_env_example.py` keeps `.env.example` honest.

Comments that cite a host or a person as the context of a measurement are not
what this is for; it looks for values, so its patterns are values specific
enough that no comment needs them.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# Where the application and its build live. web/ does not exist yet; the scan
# covers it from its first commit.
SCANNED = ("src", "tools", "deploy", "alembic", "extension", "web")

# Each a value one deployment put in the code, and what it named.
PATTERNS = {
    "the reference deployment's domain, or its owner's address": re.compile(r"kanishksachdev"),
    "the reference deployment's Authentik enrollment flow": re.compile(
        r"ecb38a8d-47a5-4eb5-afd1-fb2a480d144e"
    ),
    "one person's managed board": re.compile(r"kanishks-job-list"),
}

# Files other workstreams of #1836 are still clearing. This list only shrinks:
# a listed file that no longer holds a literal fails below, so the stream that
# clears it deletes its entry in the same change.
ALLOWED = {
    # Accounts stream: built-in invites replace the Authentik ones.
    "src/api/routers/admin/people_invites.py",
    # Extension stream: one build connects to any instance at runtime.
    "extension/README.md",
    "extension/background/index.js",
    "extension/tests/background-call.test.ts",
    "extension/tests/browser/context.spec.ts",
    "extension/tests/browser/popup.spec.ts",
    "extension/tests/queue.test.ts",
    "extension/ui/popup.tsx",
    "extension/wxt.config.ts",
}


def _tracked() -> list[str]:
    listed = subprocess.run(
        ["git", "ls-files", "-z", "--", *SCANNED],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    return [path for path in listed.split("\0") if path]


def _literals(path: str) -> list[str]:
    try:
        text = (ROOT / path).read_text(encoding="utf-8")
    except UnicodeDecodeError, FileNotFoundError:
        return []
    found = []
    for number, line in enumerate(text.splitlines(), start=1):
        for named, pattern in PATTERNS.items():
            if pattern.search(line):
                found.append(f"{path}:{number}: {named}: {line.strip()}")
    return found


def test_no_file_names_a_deployment():
    tracked = _tracked()
    assert "src/api/app.py" in tracked  # the scan itself works
    found = [hit for path in tracked if path not in ALLOWED for hit in _literals(path)]
    assert not found, (
        "a deployment's value is in the code; read it from configuration "
        "(see .env.example) instead:\n" + "\n".join(found)
    )


def test_every_allowed_file_still_needs_its_exemption():
    cleared = sorted(path for path in ALLOWED if not _literals(path))
    assert not cleared, f"no longer holds a deployment literal; delete it from ALLOWED: {cleared}"
