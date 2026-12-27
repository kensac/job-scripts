"""The starter catalog: the file is a list of boards a reader pulls, and the
admin route adds each board once."""

from __future__ import annotations

import tomllib

from api import db
from api.routers.source_management import starter_catalog
from core.fetching.boards import formats
from tests.client_support import admin_headers as admin_headers
from tests.client_support import client as client
from tests.client_support import user_headers as user_headers


def test_catalog_file_is_well_formed():
    with starter_catalog.CATALOG_FILE.open("rb") as f:
        rows = tomllib.load(f)["boards"]
    assert all(set(row) == {"name", "company", "listings_url"} for row in rows)
    assert len(rows) >= 24
    assert len({r["name"] for r in rows}) == len(rows)
    assert len({r["listings_url"].lower() for r in rows}) == len(rows)
    for row in rows:
        assert row["name"] and row["name"] == row["name"].strip() and len(row["name"]) <= 80
        assert row["company"] and row["company"] == row["company"].strip()
        board_format = formats.format_for_url(row["listings_url"])
        # A known reader, never the generic sheet-era feeds.
        assert board_format.reader is not None, row
        # Already the URL the format reduces its own pages to, so the
        # case-insensitive comparison with stored sources sees one board.
        assert board_format.board_of is not None, row
        assert row["listings_url"] in {
            b.listings_url for b in board_format.board_of(row["listings_url"])
        }, row
    # Across several formats, not one provider's boards.
    assert len({formats.kind(r["listings_url"]) for r in rows}) >= 5


def _sources():
    return {
        r["name"]: r
        for r in db.query("SELECT name, listings_url, active, company, description FROM sources")
    }


def test_adding_twice_adds_each_board_once(client, admin_headers):
    catalog = starter_catalog.starter_boards()
    before = client.get("/v1/admin/sources/starter-catalog", headers=admin_headers)
    assert before.status_code == 200
    assert {e["status"] for e in before.json()["entries"]} == {"missing"}

    first = client.post("/v1/admin/sources/starter-catalog", headers=admin_headers)
    assert first.status_code == 200
    assert [e["status"] for e in first.json()["entries"]] == ["added"] * len(catalog)
    stored = _sources()
    assert set(stored) == {b.name for b in catalog}
    for board in catalog:
        row = stored[board.name]
        assert row["listings_url"] == board.listings_url
        assert row["company"] == board.company
        assert row["active"] is True

    second = client.post("/v1/admin/sources/starter-catalog", headers=admin_headers)
    assert second.status_code == 200
    assert [e["status"] for e in second.json()["entries"]] == ["present"] * len(catalog)
    assert _sources() == stored

    group = db.query_one(
        "SELECT members FROM source_groups WHERE name = %s", (starter_catalog.BUNDLE,)
    )
    assert sorted(group["members"]) == sorted(b.name for b in catalog)


def test_a_board_already_read_is_kept_and_a_taken_name_is_not_reused(client, admin_headers):
    catalog = starter_catalog.starter_boards()
    read, named = catalog[0], catalog[1]
    # The same board in another spelling of its case, switched off by hand.
    db.execute(
        "INSERT INTO sources (name, listings_url, active) VALUES ('mine', %s, false)",
        (read.listings_url.upper(),),
    )
    db.execute(
        "INSERT INTO sources (name, listings_url) VALUES (%s, 'https://example.com/jobs')",
        (named.name,),
    )
    db.execute(
        "INSERT INTO source_groups (name, members) VALUES (%s, ARRAY['kept'])",
        (starter_catalog.BUNDLE,),
    )

    response = client.post("/v1/admin/sources/starter-catalog", headers=admin_headers)
    assert response.status_code == 200
    entries = {e["name"]: e for e in response.json()["entries"]}
    assert entries[read.name]["status"] == "present"
    assert entries[read.name]["source"] == "mine"
    assert entries[named.name]["status"] == "name_taken"
    assert entries[named.name]["source"] is None

    stored = _sources()
    assert read.name not in stored
    assert stored["mine"]["active"] is False
    assert stored[named.name]["listings_url"] == "https://example.com/jobs"
    group = db.query_one(
        "SELECT members FROM source_groups WHERE name = %s", (starter_catalog.BUNDLE,)
    )
    assert "kept" in group["members"] and "mine" in group["members"]
    assert named.name not in group["members"]


def test_the_bundle_takes_the_switched_on_reader_over_a_switched_off_copy(client, admin_headers):
    """The copy holds the catalog's own name, and pulls nothing."""
    board = starter_catalog.starter_boards()[0]
    db.execute(
        "INSERT INTO sources (name, listings_url, active) VALUES (%s, %s, false), ('keeper', %s, true)",
        (board.name, board.listings_url, board.listings_url),
    )

    response = client.post("/v1/admin/sources/starter-catalog", headers=admin_headers)
    assert response.status_code == 200
    entry = next(e for e in response.json()["entries"] if e["name"] == board.name)
    assert (entry["status"], entry["source"]) == ("present", "keeper")
    group = db.query_one(
        "SELECT members FROM source_groups WHERE name = %s", (starter_catalog.BUNDLE,)
    )
    assert "keeper" in group["members"] and board.name not in group["members"]


def test_only_an_admin_reads_or_adds_the_catalog(client, user_headers):
    assert client.get("/v1/admin/sources/starter-catalog", headers=user_headers).status_code == 403
    assert client.post("/v1/admin/sources/starter-catalog", headers=user_headers).status_code == 403
    assert db.query_one("SELECT count(*) AS n FROM sources")["n"] == 0
