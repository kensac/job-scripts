"""Managed boards in the states several managed board test modules start from."""

from __future__ import annotations

from api import db
from api.budget import entitlements
from tests.factories.jobs import make_ready_job
from tests.factories.sources import make_source


def allow_managed_board_runs(monkeypatch) -> None:
    """Give run admission a server key, a budget and the board's model, so a
    test of what a run does is not refused before it starts."""
    monkeypatch.setattr("core.routing.server_key", lambda provider: "test-server-key")
    monkeypatch.setattr(entitlements, "owner_budget", lambda groups: (True, 1_000_000))
    monkeypatch.setattr(entitlements, "owner_allowed_models", lambda groups: ["gpt-6-luna"])


def bootstrapped_board_and_job(client, admin_headers):
    """The first board the admin bootstrap route creates, and one ready posting
    in a source. Returns (board, job_id, url)."""
    source = make_source("managed-source")
    job_id, url = make_ready_job(source=source)
    response = client.post("/v1/admin/managed-boards/bootstrap", headers=admin_headers)
    assert response.status_code == 200, response.text
    board = response.json()["boards"][0]
    return board, job_id, url


def published_board() -> int:
    """A published board, slug 'engineering', with its projection stamped."""
    user = db.query_one(
        "INSERT INTO users (sub, email) VALUES ('public-board-owner', 'owner@example.com') "
        "RETURNING id"
    )
    assert user is not None
    board = db.query_one(
        "INSERT INTO managed_boards "
        "(slug, name, description, sponsor_user_id, prompt, prompt_hash, requested_model, "
        "published, public_revision, published_at, projection_updated_at) "
        "VALUES ('engineering', 'Engineering', 'Selected roles', %s, 'prompt', 'hash', "
        "'gpt-5.6-luna', true, 1, now(), now()) RETURNING id",
        (user["id"],),
    )
    assert board is not None
    return board["id"]
