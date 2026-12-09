"""docker-compose.yml and example.env, the two files an install downloads,
agree on which settings the compose file passes to the api and the worker."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).absolute().parents[1]
COMPOSE = (ROOT / "docker-compose.yml").read_text()
EXAMPLE = (ROOT / "example.env").read_text()

# Compose reads these itself rather than interpolating them into a service.
COMPOSE_OWN = {"COMPOSE_PROFILES"}
# example.env lists what docker-compose.yml passes above this line and what
# only the code reads below it.
NOT_PASSED = "# === Not passed by docker-compose.yml"


def _names(text: str) -> set[str]:
    return set(re.findall(r"^#?\s*([A-Z][A-Z0-9_]*)=", text, re.M))


def compose_reads() -> set[str]:
    """What the compose file takes from .env: ${NAME}, ${NAME:-default} and
    ${NAME:?message} ($$ escapes a literal $), and a service variable given
    with no value, which compose passes from .env as it is."""
    interpolated = re.findall(r"(?<!\$)\$\{([A-Z][A-Z0-9_]*)", COMPOSE)
    passed = re.findall(r"^ +([A-Z][A-Z0-9_]*):[ \t]*$", COMPOSE, re.M)
    return set(interpolated) | set(passed)


def test_every_setting_the_compose_file_reads_is_in_example_env():
    missing = compose_reads() - _names(EXAMPLE)
    assert not missing, f"example.env does not describe {sorted(missing)}"


def test_example_env_says_which_settings_the_compose_file_passes():
    passed, marker, not_passed = EXAMPLE.partition(NOT_PASSED)
    assert marker, f"example.env has no {NOT_PASSED!r} section"
    ignored = _names(passed) - compose_reads() - COMPOSE_OWN
    assert not ignored, f"docker-compose.yml never reads {sorted(ignored)}"
    misplaced = _names(not_passed) & compose_reads()
    assert not misplaced, f"docker-compose.yml passes {sorted(misplaced)}"


def test_the_release_pins_a_version_example_env_sets():
    """.github/workflows/release.yml rewrites this line to the tag."""
    assert re.search(r"^JOBTRACKER_VERSION=", EXAMPLE, re.M)


def test_no_app_service_replaces_the_image_entrypoint():
    """The image's entrypoint reaps the browser's exited processes; only the
    database backup, on its own image, sets one."""
    entrypoints = re.findall(r"^  ([a-z-]+):\n(?:(?:    .*|\s*)\n)*?    entrypoint:", COMPOSE, re.M)
    assert entrypoints == ["db-backup"]
