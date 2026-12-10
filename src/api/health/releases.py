"""`release_available`: a newer release of Job Scripts than this instance
runs, when an administrator turned the check on (the `update_check` key).

Off by default. When on, the health task asks GitHub's API for the newest
published release, at most every `_CHECK_EVERY`, and sends nothing but that
request. A draft or a prerelease is never newest (GitHub's `releases/latest`
leaves both out), and an image built from main has no release
(`core.build.RELEASE` is None), so it is never flagged.
"""

from __future__ import annotations

import logging
import re
import time
from typing import Any

import httpx

from api.config import legacy_get_config
from core import build

logger = logging.getLogger(__name__)

REPOSITORY = "kensac/job-scripts"
LATEST_URL = f"https://api.github.com/repos/{REPOSITORY}/releases/latest"
RELEASES_PAGE = f"https://github.com/{REPOSITORY}/releases"

# GitHub allows 60 unauthenticated requests an hour from one address; the
# health task runs more often than this, and a release a few hours late to
# the alert costs nothing.
_CHECK_EVERY = 6 * 3600.0
_TIMEOUT_SECONDS = 10.0

# (monotonic time of the last answer, the newest tag it named), per process.
_last: tuple[float, str | None] | None = None

_VERSION = re.compile(r"^(\d+)\.(\d+)\.(\d+)(?:-(.+))?$")


def _key(version: str) -> tuple[int, int, int, int] | None:
    """Sortable form of `1.4.0` or `1.4.0-rc.1`; a prerelease sorts before
    its release. None for anything else."""
    match = _VERSION.match(version)
    if match is None:
        return None
    major, minor, patch, pre = match.groups()
    return int(major), int(minor), int(patch), 0 if pre else 1


def is_newer(candidate: str, running: str) -> bool:
    """Whether release `candidate` is later than `running` (both without the
    leading v). False when either is not a version."""
    new, old = _key(candidate), _key(running)
    return new is not None and old is not None and new > old


def _fetch_newest() -> str | None:
    response = httpx.get(
        LATEST_URL,
        timeout=_TIMEOUT_SECONDS,
        headers={"Accept": "application/vnd.github+json", "User-Agent": "job-scripts"},
    )
    if response.status_code == 404:
        return None  # nothing published yet
    response.raise_for_status()
    return build.release_of(str(response.json().get("tag_name") or ""))


def newest_release() -> str | None:
    """The newest published release (`1.4.0`), from GitHub at most every
    `_CHECK_EVERY`. When GitHub cannot be reached, the last answer this
    process had, or None."""
    global _last
    now = time.monotonic()
    if _last is not None and now - _last[0] < _CHECK_EVERY:
        return _last[1]
    try:
        newest = _fetch_newest()
    except (httpx.HTTPError, ValueError) as exc:
        logger.warning(f"update check: could not read {LATEST_URL}: {exc}")
        return _last[1] if _last is not None else None
    _last = (now, newest)
    return newest


def _detect_release() -> list[dict[str, Any]]:
    running = build.RELEASE
    if not legacy_get_config("update_check") or running is None:
        return []
    newest = newest_release()
    if newest is None or not is_newer(newest, running):
        return []
    return [
        {
            "kind": "release_available",
            "subject": f"v{newest}",
            "severity": "warning",
            "message": (
                f"Job Scripts v{newest} is out; this instance runs v{running}. "
                f"Its notes, with what to do before upgrading: {RELEASES_PAGE}/tag/v{newest}"
            ),
            "detail": {
                "running": running,
                "newest": newest,
                "url": f"{RELEASES_PAGE}/tag/v{newest}",
            },
        }
    ]
