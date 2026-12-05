"""The one origin this instance is served from: `JOBTRACKER_PUBLIC_URL`.

The same-origin check on a cookie-authenticated write derives from it.
Unset, there is no public origin, and such a write is accepted only with its
CSRF token.
"""

from __future__ import annotations

import os
from urllib.parse import urlsplit

PUBLIC_URL = os.environ.get("JOBTRACKER_PUBLIC_URL", "").strip().rstrip("/")


def public_origin() -> str | None:
    """`scheme://host[:port]` of the public URL as a browser sends it in an
    `Origin` header: host lowercased and IDNA-encoded, the scheme's default
    port left out, no userinfo. None when the URL is unset or not absolute."""
    parts = urlsplit(PUBLIC_URL)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return None
    host = parts.hostname.encode("idna").decode("ascii").lower()
    if ":" in host:
        host = f"[{host}]"
    port = parts.port
    default = {"http": 80, "https": 443}[parts.scheme]
    return f"{parts.scheme}://{host}" + (f":{port}" if port and port != default else "")
