"""The source catalog's writes that no route test reaches directly: ingest
switching off a board whose pulls keep failing, and a removed source moving
every managed board that read it to a new revision."""

from __future__ import annotations

from api import db
from api.sources import catalog
from tests.client_support import admin_headers as admin_headers
from tests.client_support import client as client
from tests.config_support import write_config
from tests.factories.sources import make_source


def _active(name: str) -> bool:
    row = db.query_one("SELECT active FROM sources WHERE name = %s", (name,))
    assert row is not None
    return row["active"]


def test_a_board_is_switched_off_once_its_failures_reach_the_limit():
    write_config("ingest_give_up_after_failures", 3)
    name = make_source()

    assert not catalog.switch_off_after_failures(name, 2, RuntimeError("timed out"))
    assert _active(name)

    assert catalog.switch_off_after_failures(name, 3, RuntimeError("timed out"))
    assert not _active(name)
    # Already off: nothing more to do, and not reported as switched again.
    assert not catalog.switch_off_after_failures(name, 4, RuntimeError("timed out"))


def test_removing_a_source_moves_the_managed_boards_that_read_it(client, admin_headers):
    kept, leaving = make_source(), make_source()
    created = client.post(
        "/v1/admin/managed-boards",
        json={
            "slug": "leaving-source",
            "name": "Leaving source",
            "prompt": "Prefer backend roles",
            "requested_model": "gpt-6-luna",
            "sources": [kept, leaving],
        },
        headers=admin_headers,
    )
    assert created.status_code == 200, created.text
    board = created.json()

    response = client.delete(f"/v1/admin/sources/{leaving}?force=true", headers=admin_headers)
    assert response.status_code == 200, response.text
    assert response.json()["was_attached"]["managed_boards"] == 1

    after = client.get(f"/v1/admin/managed-boards/{board['id']}", headers=admin_headers).json()
    assert after["sources"] == [kept]
    assert after["revision"] == board["revision"] + 1
    # Unpublished, so its public revision stays where it was.
    assert after["public_revision"] == board["public_revision"]
