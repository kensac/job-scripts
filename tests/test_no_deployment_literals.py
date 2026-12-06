"""The code names no deployment.

Job Scripts is a product any instance runs; one deployment's domain, identity
provider objects or people are that deployment's configuration, not values
in the code (#1836). This scans the tracked files that build and run the
application for the values one deployment has left in it before, the way
`tests/test_env_example.py` keeps `example.env` honest.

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

# Where the application, its build, its tests and its documentation live.
SCANNED = (
    "src",
    "tools",
    "scripts",
    "deploy",
    "alembic",
    "extension",
    "web",
    "packages",
    "tests",
    "docs",
    "openapi.json",
)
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
    "where the reference deployment runs": re.compile(r"(?i)\bnuremberg\b"),
    # Cloudflare and Vercel are named legitimately (a board's Cloudflare that
    # refuses a client, R2 as an S3 service); what is one deployment's is a
    # claim that this service sits behind or runs on one of them.
    "the reference deployment's hosting, as a claim about this service": re.compile(
        r"(?i)\b(behind|on|via)\s+(cloudflare|vercel)\b"
    ),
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
    found = [hit for path in tracked if path != THIS_FILE for hit in _literals(path)]
    assert not found, (
        "a deployment's value is in the code; read it from configuration "
        "(see example.env) instead:\n" + "\n".join(found)
    )
