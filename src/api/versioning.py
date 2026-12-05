"""What a client can rely on across releases: the API version, the oldest
extension this server works with, and how a route is retired.

The policy itself is docs/api-versioning.md. This module is what enforces it:
`GET /v1/version` answers from the constants here, and `deprecated` is the one
way a route is marked for removal, so every deprecated route carries the same
headers and the same schema markers, and none is given less notice than the
policy promises.
"""

from __future__ import annotations

import datetime
import email.utils
import os
from typing import Any

from fastapi import Depends, Response

# The major version of the HTTP contract, the `v1` in every path. It changes
# only in a major release, and only when that release removes or reshapes
# something a client of the previous one relied on (docs/api-versioning.md).
API_VERSION = 1

# The oldest extension (extension/package.json `version`) this server works
# with. Raise it in the release that removes or reshapes a route the extension
# calls, to the first extension version that no longer calls it.
# tests/test_versioning.py fails when it is above the extension in this
# repository, which no install could satisfy. 0.5.0 is the version the
# extension had when this contract was introduced: an older one never reads
# it, so nothing below it is promised.
MIN_EXTENSION_VERSION = "0.5.0"


# The release this image was built as: `1.4.0` for an image built from the
# tag v1.4.0, unset for a build from main or a local run, which have no
# release and are named by their commit (`JOBTRACKER_REVISION`) instead. The
# image build passes the tag (deploy/Dockerfile).
def release_of(tag: str) -> str | None:
    """`1.4.0` for the tag v1.4.0, None for no tag."""
    return tag.strip().removeprefix("v") or None


RELEASE = release_of(os.environ.get("JOBTRACKER_RELEASE", ""))
REVISION = os.environ.get("JOBTRACKER_REVISION") or None

# How long a deprecated route keeps answering, at least, between the release
# that marks it and the one that removes it. Removing a route is a breaking
# change and lands only in a major release, so the real interval is this or
# the time to the next major release, whichever is longer.
MINIMUM_NOTICE = datetime.timedelta(days=180)


def _http_date(day: datetime.date) -> str:
    """RFC 9110 IMF-fixdate, midnight UTC: what RFC 8594's `Sunset` holds."""
    moment = datetime.datetime.combine(day, datetime.time(), datetime.UTC)
    return email.utils.format_datetime(moment, usegmt=True)


def _structured_date(day: datetime.date) -> str:
    """An RFC 9651 Date item, `@` and Unix seconds: what RFC 9745's
    `Deprecation` holds."""
    moment = datetime.datetime.combine(day, datetime.time(), datetime.UTC)
    return f"@{int(moment.timestamp())}"


def deprecated(
    *,
    since: datetime.date,
    sunset: datetime.date,
    replacement: str,
    dependencies: list[Any] | None = None,
) -> dict[str, Any]:
    """The route arguments that mark a route deprecated:

        @router.get("/old", **deprecated(
            since=date(2027, 1, 4), sunset=date(2027, 7, 5), replacement="/v1/new"
        ))

    Every response then carries `Deprecation` (RFC 9745, when it was
    deprecated) and `Sunset` (RFC 8594, the first day it may stop
    answering). The schema marks the operation `deprecated` and carries
    `x-sunset`, which the breaking-change check in CI reads (removing the
    route before that day fails it; after, it needs the
    `changelog:breaking-change` label, as any removal does), and
    `x-replaced-by`. No `Link` names the
    replacement: behind the web app's `/api` proxy a path the API writes
    resolves against the wrong root.

    A route is deprecated only while it still works and has a replacement
    (docs/agents/engineering-standards.md), so `replacement` is required.
    The route's own dependencies, if any, go in `dependencies`.

    The headers are set on the response FastAPI builds from the return
    value. A route that returns a `Response` object itself sets them on it.
    """
    if not replacement.startswith("/"):
        raise ValueError(
            f"replacement is a path on this API, such as /v1/user/jobs: {replacement!r}"
        )
    if sunset < since + MINIMUM_NOTICE:
        raise ValueError(
            f"a route deprecated on {since} answers until at least "
            f"{since + MINIMUM_NOTICE} (docs/api-versioning.md); sunset {sunset} is sooner"
        )
    headers = {
        "Deprecation": _structured_date(since),
        "Sunset": _http_date(sunset),
    }

    def announce(response: Response) -> None:
        response.headers.update(headers)

    return {
        "deprecated": True,
        "dependencies": [*(dependencies or []), Depends(announce)],
        "openapi_extra": {"x-sunset": sunset.isoformat(), "x-replaced-by": replacement},
    }
