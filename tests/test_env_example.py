"""`example.env` lists exactly the environment variables the code reads (the
api, the worker and the web app), and the ones docker-compose.yml reads
itself.

A template was deleted once (#505) because it drifted from the code and named
variables nothing read. This keeps the second copy honest both ways: a
variable the code starts reading fails here until it is listed, and one the
code stops reading fails here until it is removed.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

READS = re.compile(
    r"""(?:environ(?:\.get)?\s*[\[(]|getenv\(|env_list\(|_?required_env\(|api_key_env=)"""
    r"""\s*["']([A-Z][A-Z0-9_]*)["']"""
)
# The web app's reads, in its TypeScript and its Next configuration.
WEB_READS = re.compile(r"process\.env\.([A-Z][A-Z0-9_]*)")
# Set by the code for its own children, or the operating system's, or by Next
# itself (NEXT_PUBLIC_BASE_PATH is WEB_BASE_PATH, which next.config.mjs
# passes on), not config.
NOT_CONFIG = {"PGOPTIONS", "USER", "NODE_ENV", "NEXT_RUNTIME", "NEXT_PUBLIC_BASE_PATH"}
# Read where the scan does not look: the Makefile and conftest read the local
# databases.
READ_ELSEWHERE = {"TEST_DATABASE_URL", "JOBTRACKER_DEV_DATABASE_URL"}


def _read() -> set[str]:
    read: set[str] = set()
    for folder in ("src", "tools", "scripts", "alembic"):
        for path in (ROOT / folder).rglob("*.py"):
            read |= set(READS.findall(path.read_text()))
    assert "DATABASE_URL" in read  # the scan itself works
    return read - NOT_CONFIG


def _web_read() -> set[str]:
    """What the web app reads. Apart from `_read`, which is the api's and
    the worker's: core.secret_env serves those, not the web container."""
    read: set[str] = set()
    web = subprocess.run(
        ["git", "ls-files", "-z", "--", "web"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.split("\0")
    for name in web:
        if re.search(r"\.(ts|tsx|mjs)$", name) and not re.search(r"\.test\.|(^|/)e2e/", name):
            read |= set(WEB_READS.findall((ROOT / name).read_text()))
    assert "JOBTRACKER_API_URL" in read  # the scan itself works
    return read - NOT_CONFIG


def _listed() -> set[str]:
    text = (ROOT / "example.env").read_text()
    return set(re.findall(r"^#?\s*([A-Z][A-Z0-9_]*)=", text, re.M))


def test_every_variable_the_code_reads_is_listed():
    assert (_read() | _web_read()) - _listed() == set()


def test_every_listed_variable_is_read():
    from tests.test_compose_settings import COMPOSE_OWN, compose_reads

    unread = _listed() - _read() - _web_read() - READ_ELSEWHERE - compose_reads() - COMPOSE_OWN
    assert unread == set()
