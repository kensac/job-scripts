"""Request headers for a signed-in person, as the auth proxy sends them.

The user_headers, other_user_headers and admin_headers fixtures in
tests/client_support.py build on these; a test that needs a third person, or one in other groups, calls
auth_headers directly.
"""

from __future__ import annotations

import os

# conftest sets this before importing any module that reads it.
SERVICE_TOKEN = os.environ["JOBTRACKER_SERVICE_TOKEN"]


def auth_headers(sub: str, email: str, groups: list[str]) -> dict[str, str]:
    return {
        "X-Service-Token": SERVICE_TOKEN,
        "X-User-Sub": sub,
        "X-User-Email": email,
        "X-User-Name": sub,
        "X-User-Groups": ",".join(groups),
    }
