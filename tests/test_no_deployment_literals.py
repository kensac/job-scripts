"""The code names no deployment.

Job Scripts is a product any instance runs; one deployment's domain, identity
provider objects or people are that deployment's configuration, not values
in the code (#1836). This scans the tracked files that build and run the
application for the values one deployment has left in it before, the way
`tests/test_env_example.py` keeps `.env.example` honest.

It also looks in comments, docstrings and test data for the owner's name and
the reference deployment's host names: a measurement keeps its context as a
generic one ("a worker about 100 ms from the database"), a decision is the
maintainer's, and a test names a synthetic person or worker.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# Where the application, its build and its tests live.
SCANNED = ("src", "tools", "deploy", "alembic", "extension", "web", "tests")
# This file names the patterns, so it is the one place they may appear.
THIS_FILE = Path(__file__).resolve().relative_to(ROOT).as_posix()

# Each a value one deployment put in the code, and what it named.
PATTERNS = {
    "the reference deployment's domain, or its owner's address": re.compile(r"kanishksachdev"),
    "the reference deployment's Authentik enrollment flow": re.compile(
        r"ecb38a8d-47a5-4eb5-afd1-fb2a480d144e"
    ),
    "one person's managed board": re.compile(r"kanishks-job-list"),
    "the reference deployment's owner, by name": re.compile(r"(?i)\bkanishk"),
    "one of the reference deployment's hosts or networks": re.compile(
        r"(?i)\b(hetzner|optiplex|gcp-vps|jobtracker-db|homelab|tailnet)\b"
    ),
}

# Files other workstreams of #1836 are still clearing. This list only shrinks:
# a listed file that no longer holds a literal fails below, so the stream that
# clears it deletes its entry in the same change.
ALLOWED = {
    # Accounts stream: built-in invites replace the Authentik ones.
    "src/api/routers/admin/people_invites.py",
    # Comments naming the owner or a host, in files open pull requests were
    # changing when the rest were cleared.
    "extension/background/policy.js",
    "extension/runtime/preferences.js",
    "extension/runtime/report-capture.js",
    "extension/tests/workday.test.ts",
    "src/api/budget/__init__.py",
    "src/api/config_keys/catalog.py",
    "src/api/config_keys/fetching.py",
    "src/api/orm/platform.py",
    "src/api/routers/filtering/run_controls.py",
    "src/api/routers/users_routes/settings.py",
    "tests/test_admin_checks.py",
    "tests/test_api_settings.py",
    "web/app/(tracker)/(app)/apply/page.test.tsx",
    "web/app/(tracker)/(app)/filters/criteria.tsx",
    "web/app/(tracker)/(app)/stats/page.tsx",
    "web/app/(tracker)/components/application-panel.tsx",
    "web/app/(tracker)/components/html-mail-body.tsx",
    "web/app/(tracker)/components/jobs-grid/columns.tsx",
    "web/app/(tracker)/components/jobs-grid/index.tsx",
    "web/app/(tracker)/components/message-assign-modal.tsx",
    "web/app/(tracker)/components/resolve-item-card.tsx",
    "web/app/(tracker)/components/shell.tsx",
    "web/app/(tracker)/components/status-select.tsx",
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
    assert THIS_FILE in tracked
    found = [
        hit
        for path in tracked
        if path not in ALLOWED and path != THIS_FILE
        for hit in _literals(path)
    ]
    assert not found, (
        "a deployment's value is in the code; read it from configuration "
        "(see .env.example) instead:\n" + "\n".join(found)
    )


def test_every_allowed_file_still_needs_its_exemption():
    cleared = sorted(path for path in ALLOWED if not _literals(path))
    assert not cleared, f"no longer holds a deployment literal; delete it from ALLOWED: {cleared}"
