"""Where this instance is served from: JOBTRACKER_PUBLIC_URL.

One URL, the web app's: an origin, plus the base path when the app is mounted
under one. Every link the application hands a person (a digest's board and
unsubscribe links, a health alert's admin link, the Gmail OAuth redirect) is a
path under it, so a deployment sets one variable and no code names a site.

Unset, the instance has no address to link to. Nothing guesses one: mail that
would carry a link is skipped and says so, and Gmail connect accepts no
redirect. A value that is not an absolute http(s) URL stops the process at
import, because every link built from it would be wrong.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from urllib.parse import urlsplit

# The paths under PUBLIC_URL the web app serves and the API links to. Renaming
# one is a change to both sides.
BOARD = "/"
UNSUBSCRIBE = "/unsubscribe"
ADMIN = "/admin"
GMAIL_CALLBACK = "/settings/gmail/callback"


def parse_public_url(raw: str) -> str | None:
    """The configured URL without a trailing slash, None when unset."""
    value = raw.strip()
    if not value:
        return None
    parts = urlsplit(value)
    if parts.scheme not in ("http", "https") or not parts.netloc or parts.query or parts.fragment:
        raise ValueError(
            f"JOBTRACKER_PUBLIC_URL must be an absolute http(s) URL with no query or "
            f"fragment, such as https://jobs.example.com; got {value!r}"
        )
    return value.rstrip("/")


def read_public_url(environ: Mapping[str, str]) -> str | None:
    """JOBTRACKER_APP_URL is the name hosts were configured with before this
    one existed, and it held the same URL. It is read only when
    JOBTRACKER_PUBLIC_URL is unset, so a host keeps its links across the
    rename; delete it once no host sets it."""
    return parse_public_url(
        environ.get("JOBTRACKER_PUBLIC_URL") or environ.get("JOBTRACKER_APP_URL") or ""
    )


PUBLIC_URL = read_public_url(os.environ)


def link(path: str) -> str | None:
    """`path` under the instance's URL, None when the instance has none."""
    if PUBLIC_URL is None:
        return None
    return PUBLIC_URL + ("" if path == BOARD else path)
