"""The API under test and the signed-in people who call it.

A test module that calls the API imports the fixtures it uses by name:

    from tests.client_support import admin_headers as admin_headers
    from tests.client_support import client as client

Every header fixture signs its person in through `client`, so a module that
imports one imports `client` too. They live here rather than in conftest so
that a test that never calls the API does not import the app.
"""

from __future__ import annotations

import pytest

from api import db
from tests.auth_support import auth_headers


@pytest.fixture
def client(request):
    """The API, with the board's membership recomputed before any board or
    per-object read. In production a worker recomputes a person's board
    within a minute of a preference write and every board_refresh_minutes;
    the tests assert what the predicate admits, not the worker's timing, so
    the read itself triggers the recompute. A test that is ABOUT the timing
    opts out with the no_board_recompute marker."""
    from fastapi.testclient import TestClient

    from api.app import app
    from api.board import visibility

    tc = TestClient(app)
    if request.node.get_closest_marker("no_board_recompute"):
        return tc
    original = tc.request

    def recomputing(method, url, *args, **kwargs):
        headers = kwargs.get("headers") or {}
        path = str(url)
        sub = headers.get("X-User-Sub")
        if sub and path.startswith(("/v1/user/jobs", "/v1/requirements", "/v1/jobs/")):
            row = db.query_one("SELECT id FROM users WHERE sub = %s", (sub,))
            if row:
                visibility.recompute(row["id"])
        return original(method, url, *args, **kwargs)

    tc.request = recomputing  # type: ignore[method-assign]
    return tc


def _signed_in(client, sub: str, email: str, groups: list[str]) -> dict[str, str]:
    """Headers for a person whose user row the bootstrap route has created."""
    headers = auth_headers(sub, email, groups)
    resp = client.post("/v1/users/bootstrap", headers=headers)
    assert resp.status_code == 200, resp.text
    return headers


@pytest.fixture
def user_headers(client) -> dict:
    return _signed_in(client, "test-user", "user@example.com", ["internal-testers"])


@pytest.fixture
def other_user_headers(client) -> dict:
    """A second, unrelated signed-in user. Every object-level authorization
    test needs one, and the suite had none - which is why four cross-user
    holes sat open behind fully-correct route-level gating."""
    return _signed_in(client, "test-user-2", "user2@example.com", ["internal-testers"])


@pytest.fixture
def admin_headers(client) -> dict:
    return _signed_in(client, "test-admin", "admin@example.com", ["jobtracker-admins"])
