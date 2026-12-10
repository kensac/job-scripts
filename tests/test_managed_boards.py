from __future__ import annotations

import pytest

from api import db
from core.filters import compute_filter_hash
from tests.client_support import admin_headers as admin_headers
from tests.client_support import client as client
from tests.factories import f as f
from tests.factories import user_id_for_subject


def _source(name: str) -> None:
    db.execute(
        "INSERT INTO sources (name, listings_url) VALUES (%s, %s)", (name, f"https://{name}")
    )


def _create(client, headers, **overrides):
    body = {
        "slug": "software-engineering",
        "name": "Software Engineering",
        "prompt": "Prefer backend roles",
        "requested_model": "gpt-6-luna",
        "execution_mode": "managed_filter",
        "sources": ["source-b", "source-a"],
        **overrides,
    }
    return client.post("/v1/admin/managed-boards", json=body, headers=headers)


def test_managed_board_create_get_and_list_are_typed_and_deterministic(client, admin_headers):
    _source("source-a")
    _source("source-b")

    response = _create(client, admin_headers, on_ambiguous="filter")
    assert response.status_code == 200, response.text
    board = response.json()
    sponsor = user_id_for_subject("test-admin")
    assert board == {
        "id": board["id"],
        "slug": "software-engineering",
        "name": "Software Engineering",
        "description": "",
        "sponsor_user_id": sponsor,
        "prompt": "Prefer backend roles",
        "prompt_hash": compute_filter_hash("Prefer backend roles", "filter"),
        "requested_model": "gpt-6-luna",
        "execution_mode": "managed_filter",
        "on_ambiguous": "filter",
        "fail_closed": False,
        "bypass_sponsorship_filter": False,
        "criteria": {
            "date_posted_after": None,
            "max_age_days": None,
            "excluded_locations": [],
            "included_locations": [],
            "included_terms": [],
        },
        "title_gate": None,
        "published": False,
        "revision": 1,
        "public_revision": None,
        "projection_updated_at": None,
        "published_at": None,
        "unpublished_at": None,
        "created_at": board["created_at"],
        "updated_at": board["updated_at"],
        "sources": ["source-a", "source-b"],
    }
    assert (
        client.get(f"/v1/admin/managed-boards/{board['id']}", headers=admin_headers).json() == board
    )
    assert client.get("/v1/admin/managed-boards", headers=admin_headers).json() == {
        "boards": [
            board
            | {"jobs_on_board": 0, "open_feedback": 0, "week_cost_usd": 0.0, "latest_run": None}
        ],
        "public_lists_enabled": False,
    }


@pytest.mark.parametrize(
    ("overrides", "status", "code"),
    [
        ({"slug": "Not-Kebab"}, 422, None),
        ({"on_ambiguous": "reject"}, 400, "INVALID_ON_AMBIGUOUS"),
        ({"requested_model": "imaginary-model"}, 400, "UNKNOWN_MODEL"),
        ({"sources": ["source-a", "source-a"]}, 400, "DUPLICATE_SOURCE"),
        ({"sources": ["missing"]}, 400, "UNKNOWN_SOURCE"),
        ({"criteria": {"max_age_days": 0}}, 422, None),
    ],
)
def test_managed_board_create_refusals(client, admin_headers, overrides, status, code):
    _source("source-a")
    response = _create(client, admin_headers, **overrides)
    assert response.status_code == status
    if code:
        assert response.json()["detail"]["code"] == code
    assert db.query_one("SELECT count(*) AS n FROM managed_boards")["n"] == 0


def test_managed_board_duplicate_slug_and_immutable_sponsor_are_refused(client, admin_headers):
    _source("source-a")
    _source("source-b")
    first = _create(client, admin_headers)
    assert first.status_code == 200
    duplicate = _create(client, admin_headers)
    assert duplicate.status_code == 409
    assert duplicate.json()["detail"]["code"] == "DUPLICATE_SLUG"
    board_id = first.json()["id"]
    response = client.patch(
        f"/v1/admin/managed-boards/{board_id}",
        json={"expected_revision": 1, "sponsor_user_id": 999},
        headers=admin_headers,
    )
    assert response.status_code == 422

    renamed = client.patch(
        f"/v1/admin/managed-boards/{board_id}",
        json={"expected_revision": 1, "slug": "changed"},
        headers=admin_headers,
    )
    assert renamed.status_code == 200
    assert renamed.json()["slug"] == "changed"


def test_managed_board_patch_is_atomic_revisioned_and_publish_is_explicit(client, admin_headers):
    _source("source-a")
    _source("source-b")
    board = _create(client, admin_headers).json()
    changed = client.patch(
        f"/v1/admin/managed-boards/{board['id']}",
        json={
            "expected_revision": 1,
            "prompt": "Only platform roles",
            "on_ambiguous": "filter",
            "sources": ["source-a"],
            "published": True,
        },
        headers=admin_headers,
    )
    assert changed.status_code == 200, changed.text
    current = changed.json()
    assert current["revision"] == 2
    assert current["public_revision"] == 1
    assert current["published"] is True and current["published_at"] is not None
    assert current["sources"] == ["source-a"]
    assert current["prompt_hash"] == compute_filter_hash("Only platform roles", "filter")

    stale = client.patch(
        f"/v1/admin/managed-boards/{board['id']}",
        json={"expected_revision": 1, "name": "Lost update"},
        headers=admin_headers,
    )
    assert stale.status_code == 409
    assert stale.json()["detail"]["current_revision"] == 2
    assert (
        db.query_one("SELECT name FROM managed_boards WHERE id = %s", (board["id"],))["name"]
        == "Software Engineering"
    )

    republished_config = client.patch(
        f"/v1/admin/managed-boards/{board['id']}",
        json={"expected_revision": 2, "name": "Platform Engineering"},
        headers=admin_headers,
    ).json()
    assert republished_config["revision"] == 3
    assert republished_config["public_revision"] == 2

    unpublished = client.patch(
        f"/v1/admin/managed-boards/{board['id']}",
        json={"expected_revision": 3, "published": False},
        headers=admin_headers,
    ).json()
    assert unpublished["revision"] == 4
    assert unpublished["published"] is False
    assert unpublished["public_revision"] == 3
    assert unpublished["published_at"] == current["published_at"]
    assert unpublished["unpublished_at"] is not None

    republished = client.patch(
        f"/v1/admin/managed-boards/{board['id']}",
        json={"expected_revision": 4, "published": True},
        headers=admin_headers,
    ).json()
    assert republished["revision"] == 5 and republished["public_revision"] == 4
    assert republished["published_at"] is not None and republished["unpublished_at"] is None

    db.execute(
        "UPDATE managed_boards SET public_revision = public_revision + 1, projection_updated_at = now() WHERE id = %s",
        (board["id"],),
    )
    projected = client.get(f"/v1/admin/managed-boards/{board['id']}", headers=admin_headers).json()
    assert projected["revision"] == 5 and projected["public_revision"] == 5


def test_managed_board_patch_replaces_criteria_and_title_gate(client, admin_headers):
    _source("source-a")
    _source("source-b")
    board = _create(client, admin_headers).json()
    gated = client.patch(
        f"/v1/admin/managed-boards/{board['id']}",
        json={
            "expected_revision": 1,
            "criteria": {"max_age_days": 30, "included_terms": ["intern"]},
            "title_gate": {"recipe": "internship_v1"},
        },
        headers=admin_headers,
    )
    assert gated.status_code == 200, gated.text
    assert gated.json()["criteria"]["max_age_days"] == 30
    assert gated.json()["criteria"]["included_terms"] == ["intern"]
    assert gated.json()["title_gate"]["recipe"] == "internship_v1"

    cleared = client.patch(
        f"/v1/admin/managed-boards/{board['id']}",
        json={"expected_revision": 2, "title_gate": None},
        headers=admin_headers,
    )
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["title_gate"] is None
    assert cleared.json()["criteria"]["max_age_days"] == 30


def test_publishing_without_sources_rolls_back_revision(client, admin_headers):
    response = _create(client, admin_headers, sources=[])
    board = response.json()
    failed = client.patch(
        f"/v1/admin/managed-boards/{board['id']}",
        json={"expected_revision": 1, "name": "Should roll back", "published": True},
        headers=admin_headers,
    )
    assert failed.status_code == 400
    assert failed.json()["detail"]["code"] == "NO_SOURCES"
    assert db.query_one(
        "SELECT name, revision FROM managed_boards WHERE id = %s", (board["id"],)
    ) == {"name": "Software Engineering", "revision": 1}


def test_source_delete_reports_and_force_removes_managed_board_membership(client, admin_headers):
    _source("source-a")
    board = _create(client, admin_headers, sources=["source-a"]).json()
    refused = client.delete("/v1/admin/sources/source-a", headers=admin_headers)
    assert refused.status_code == 409
    assert refused.json()["detail"]["attached"]["managed_boards"] == 1
    deleted = client.delete("/v1/admin/sources/source-a?force=true", headers=admin_headers)
    assert deleted.status_code == 200
    assert deleted.json()["was_attached"]["managed_boards"] == 1
    assert db.query_one(
        "SELECT b.revision, count(s.source) AS sources FROM managed_boards b "
        "LEFT JOIN managed_board_sources s ON s.managed_board_id = b.id "
        "WHERE b.id = %s GROUP BY b.id",
        (board["id"],),
    ) == {"revision": 2, "sources": 0}


def test_bootstrap_creates_three_draft_boards_and_is_idempotent(client, admin_headers, monkeypatch):
    """The starter boards are the search presets, unedited, and a board that
    reuses the sponsor's own filters. Nothing in them is one person's scope:
    no place, no career stage beyond the presets' own."""
    from core.search_presets import ANY_FIELD_PRESET, SOFTWARE_DATA_ML_PRESET

    _source("active-a")
    _source("active-b")
    db.execute("UPDATE sources SET active = false WHERE name = 'active-b'")

    first = client.post("/v1/admin/managed-boards/bootstrap", headers=admin_headers)
    assert first.status_code == 200, first.text
    boards = first.json()["boards"]
    assert [board["slug"] for board in boards] == [
        "software-data-ml",
        "any-field",
        "sponsor-picks",
    ]
    assert [board["name"] for board in boards] == [
        "Software, data and ML",
        "Any field",
        "Sponsor's Picks",
    ]
    for board, preset in zip(boards, (SOFTWARE_DATA_ML_PRESET, ANY_FIELD_PRESET), strict=False):
        assert board["execution_mode"] == "managed_filter"
        assert board["prompt"] == preset.prompt
        # The preset's own hash, so the title screen written for the prompt
        # screens the board.
        assert board["on_ambiguous"] == preset.on_ambiguous
        assert board["prompt_hash"] == preset.prompt_hash
    for board in boards:
        assert board["requested_model"] == "gpt-6-luna"
        assert board["fail_closed"] is True
        assert board["criteria"] == {
            "date_posted_after": None,
            "max_age_days": 7,
            "excluded_locations": [],
            "included_locations": [],
            "included_terms": [],
        }
        # A gate that is set is enforced; neither starter recipe is measured
        # well enough to enforce on a new board.
        assert board["title_gate"] is None
        assert board["sources"] == ["active-a"]
        assert board["published"] is False and board["revision"] == 1
    assert boards[2]["execution_mode"] == "sponsor_filter_reuse"

    repeated = client.post("/v1/admin/managed-boards/bootstrap", headers=admin_headers)
    assert repeated.status_code == 200
    assert repeated.json() == first.json()
    assert db.query_one("SELECT count(*) AS n FROM managed_boards")["n"] == 3
    assert db.query_one("SELECT count(*) AS n FROM users")["n"] == 1
    assert db.query_one("SELECT count(*) AS n FROM user_jobs")["n"] == 0


def test_bootstrap_leaves_a_board_at_an_earlier_versions_slug_alone(client, admin_headers):
    """Bootstrap finds boards by slug and creates only the ones missing, so an
    instance that ran an earlier version keeps those boards as they were."""
    _source("source-a")
    _source("source-b")
    earlier = _create(client, admin_headers, slug="sponsor-job-list", name="An earlier board")
    assert earlier.status_code == 200, earlier.text

    response = client.post("/v1/admin/managed-boards/bootstrap", headers=admin_headers)
    assert response.status_code == 200, response.text
    assert db.query_one(
        "SELECT name, revision FROM managed_boards WHERE slug = 'sponsor-job-list'"
    ) == {"name": "An earlier board", "revision": 1}
    assert db.query_one("SELECT count(*) AS n FROM managed_boards")["n"] == 4


def test_bootstrap_drift_refuses_and_rolls_back_both_boards(client, admin_headers):
    first = client.post("/v1/admin/managed-boards/bootstrap", headers=admin_headers)
    assert first.status_code == 200
    ids = [board["id"] for board in first.json()["boards"]]
    db.execute("DELETE FROM managed_boards WHERE id = %s", (ids[0],))
    db.execute("UPDATE managed_boards SET prompt = 'drift' WHERE id = %s", (ids[1],))

    response = client.post("/v1/admin/managed-boards/bootstrap", headers=admin_headers)
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "BOOTSTRAP_DRIFT"
    assert db.query_one("SELECT count(*) AS n FROM managed_boards")["n"] == 2
    assert (
        db.query_one("SELECT prompt FROM managed_boards WHERE id = %s", (ids[1],))["prompt"]
        == "drift"
    )


def test_a_board_that_bypasses_the_clearance_gate_admits_restricted_postings(
    client, admin_headers, f, set_config
):
    """Aerospace postings are mostly citizenship, clearance or ITAR bound: 94 of
    117 decided in a week of production. A board for that field opts out of
    the clearance gate the way a person does, and the closed gate still holds.
    An instance that does not apply the check admits them for every board."""
    from api import managed_boards

    set_config("clearance_check_enabled", True)
    _source("source-a")
    _source("source-b")
    _, open_url = f.make_ready_job(source="source-a")
    _, restricted_url = f.make_ready_job(source="source-a", clearance="rejected")
    _, closed_url = f.make_ready_job(source="source-a", closed="rejected")
    board = _create(client, admin_headers).json()

    def candidate_urls() -> set[str]:
        loaded = managed_boards._board(board["id"])
        assert loaded is not None
        return {c.url for c in managed_boards._candidates(loaded)}

    assert candidate_urls() == {open_url}
    set_config("clearance_check_enabled", False)
    assert candidate_urls() == {open_url, restricted_url}
    set_config("clearance_check_enabled", True)
    response = client.patch(
        f"/v1/admin/managed-boards/{board['id']}",
        json={"expected_revision": board["revision"], "bypass_sponsorship_filter": True},
        headers=admin_headers,
    )
    assert response.status_code == 200, response.text
    assert response.json()["bypass_sponsorship_filter"] is True
    assert candidate_urls() == {open_url, restricted_url}
    assert closed_url not in candidate_urls()


@pytest.mark.parametrize(
    ("held", "model"),
    [
        ({"ANTHROPIC_API_KEY"}, "claude-haiku-5-5"),
        ({"GEMINI_API_KEY"}, "gemini-3.5-flash-lite"),
        ({"OPENAI_API_KEY", "ANTHROPIC_API_KEY"}, "gpt-6-luna"),
    ],
)
def test_bootstrap_creates_boards_on_a_provider_the_instance_holds_a_key_for(
    client, admin_headers, monkeypatch, held, model
):
    """Starter boards on an instance without an OpenAI key were created on
    gpt-6-luna and every run refused NO_SERVER_KEY."""
    from core import providers

    for provider in providers.PROVIDERS.values():
        if provider.api_key_env in held:
            monkeypatch.setenv(provider.api_key_env, "test")
        else:
            monkeypatch.delenv(provider.api_key_env, raising=False)
    _source("active-a")
    r = client.post("/v1/admin/managed-boards/bootstrap", headers=admin_headers)
    assert r.status_code == 200, r.text
    assert {board["requested_model"] for board in r.json()["boards"]} == {model}
