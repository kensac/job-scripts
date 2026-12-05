"""docker-compose.yml and example.env, the two files an install downloads,
name the same settings."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
COMPOSE = (ROOT / "docker-compose.yml").read_text()
EXAMPLE = (ROOT / "example.env").read_text()

# Compose reads these itself rather than interpolating them into a service.
COMPOSE_OWN = {"COMPOSE_PROFILES"}


def _interpolated() -> set[str]:
    # ${NAME}, ${NAME:-default}, ${NAME:?message}; $$ escapes a literal $.
    return set(re.findall(r"(?<!\$)\$\{([A-Z][A-Z0-9_]*)", COMPOSE))


def _documented() -> set[str]:
    return set(re.findall(r"^#?\s*([A-Z][A-Z0-9_]*)=", EXAMPLE, re.M))


def test_every_setting_the_compose_file_reads_is_in_example_env():
    missing = _interpolated() - _documented()
    assert not missing, f"example.env does not describe {sorted(missing)}"


def test_example_env_names_nothing_the_compose_file_ignores():
    ignored = _documented() - _interpolated() - COMPOSE_OWN
    assert not ignored, f"docker-compose.yml never reads {sorted(ignored)}"


def test_the_release_pins_a_version_example_env_sets():
    """.github/workflows/release.yml rewrites this line to the tag."""
    assert re.search(r"^JOBTRACKER_VERSION=", EXAMPLE, re.M)


def test_no_app_service_replaces_the_image_entrypoint():
    """The image's entrypoint reaps the browser's exited processes; only the
    database backup, on its own image, sets one."""
    entrypoints = re.findall(r"^  ([a-z-]+):\n(?:(?:    .*|\s*)\n)*?    entrypoint:", COMPOSE, re.M)
    assert entrypoints == ["db-backup"]
