"""Exclusions match places: "UK" hides "London" once London is a classified
row, and a never-seen string, on either side, hides nothing."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from api import db
from tasks.derivations import locations
from tests.client_support import admin_headers as admin_headers
from tests.client_support import client as client
from tests.client_support import user_headers as user_headers
from tests.factories.batches import make_batch_result
from tests.factories.users import make_filter, subscribe, user_id_for_subject
from tests.factories.verdicts import make_verdict
from tests.job_board_support import board_job_ids, insert_job, pass_closed_check


def _criteria(client, user_headers, excluded):
    r = client.put(
        "/v1/user/settings",
        json={"criteria": {"excluded_locations": excluded}},
        headers=user_headers,
    )
    assert r.status_code == 200, r.text


def _board(client, user_headers, source):
    return board_job_ids(
        client.get("/v1/user/jobs", params={"source": source}, headers=user_headers).json()
    )


def test_a_country_criterion_hides_its_cities_and_an_unclassified_string_hides_nothing(
    client, user_headers
):
    uid = user_id_for_subject("test-user")
    london = insert_job("src-loc", "https://x.test/l1", locations=["London"])
    toronto = insert_job("src-loc", "https://x.test/l2", locations=["Toronto, ON"])
    unknown = insert_job("src-loc", "https://x.test/l3", locations=["Zorbulon Campus"])
    sf = insert_job("src-loc", "https://x.test/l4", locations=["SF"])
    remote_uk = insert_job("src-loc", "https://x.test/l5", locations=["Remote - United Kingdom"])
    for i in range(1, 6):
        pass_closed_check(f"https://x.test/l{i}")
    subscribe(uid, "src-loc")
    for text, country, region, city, remote in (
        ("London", "GB", "", "London", False),
        ("Toronto, ON", "CA", "ON", "Toronto", False),
        ("SF", "US", "CA", "San Francisco", False),
        ("Remote - United Kingdom", "GB", "", "", True),
        ("UK", "GB", "", "", False),
        ("Canada", "CA", "", "", False),
    ):
        locations.store(
            text,
            locations.LocationExtract(country=country, region=region, city=city, remote=remote),
            "test",
        )

    _criteria(client, user_headers, ["UK", "Canada"])
    visible = _board(client, user_headers, "src-loc")
    assert london not in visible and toronto not in visible and remote_uk not in visible
    assert unknown in visible and sf in visible

    # A criterion that is not a classified row excludes nothing, and neither
    # does a word: places, not text.
    _criteria(client, user_headers, ["Zorbulon", "London"])
    visible = _board(client, user_headers, "src-loc")
    assert unknown in visible and london not in visible and toronto in visible


def test_an_include_list_keeps_only_those_places(client, user_headers):
    uid = user_id_for_subject("test-user")
    us = insert_job("src-inc", "https://x.test/i1", locations=["Austin, TX"])
    remote = insert_job("src-inc", "https://x.test/i2", locations=["Remote"])
    india = insert_job("src-inc", "https://x.test/i3", locations=["Bengaluru"])
    both = insert_job("src-inc", "https://x.test/i4", locations=["Bengaluru", "New York, NY"])
    nowhere = insert_job("src-inc", "https://x.test/i5", locations=[])
    unknown = insert_job("src-inc", "https://x.test/i6", locations=["Zorbulon Campus"])
    for i in range(1, 7):
        pass_closed_check(f"https://x.test/i{i}")
    subscribe(uid, "src-inc")
    for text, country, region, city, rem in (
        ("Austin, TX", "US", "TX", "Austin", False),
        ("Remote", "", "", "", True),
        ("Bengaluru", "IN", "", "Bengaluru", False),
        ("New York, NY", "US", "NY", "New York", False),
        ("United States", "US", "", "", False),
    ):
        locations.store(
            text,
            locations.LocationExtract(country=country, region=region, city=city, remote=rem),
            "t",
        )
    r = client.put(
        "/v1/user/settings",
        json={"criteria": {"included_locations": ["United States", "Remote"]}},
        headers=user_headers,
    )
    assert r.status_code == 200, r.text
    visible = _board(client, user_headers, "src-inc")
    assert us in visible and remote in visible and both in visible and nowhere in visible
    assert india not in visible and unknown not in visible


def test_a_remote_criterion_hides_remote_postings_only(client, user_headers):
    uid = user_id_for_subject("test-user")
    remote = insert_job("src-rem", "https://x.test/r1", locations=["Remote in USA"])
    office = insert_job("src-rem", "https://x.test/r2", locations=["Austin, TX"])
    pass_closed_check("https://x.test/r1")
    pass_closed_check("https://x.test/r2")
    subscribe(uid, "src-rem")
    locations.store("Remote in USA", locations.LocationExtract(country="US", remote=True), "test")
    locations.store(
        "Austin, TX", locations.LocationExtract(country="US", region="TX", city="Austin"), "test"
    )
    locations.store("Remote", locations.LocationExtract(remote=True), "test")
    _criteria(client, user_headers, ["Remote"])
    visible = _board(client, user_headers, "src-rem")
    assert remote not in visible and office in visible


@pytest.mark.asyncio
async def test_the_sweep_classifies_every_unseen_string_once(monkeypatch, client, user_headers):
    insert_job("src-sw", "https://x.test/s1", locations=["Bengaluru", "Hyderabad"])
    insert_job("src-sw", "https://x.test/s2", locations=["Bengaluru"])
    _criteria(client, user_headers, ["India"])
    locations.store("Hyderabad", locations.LocationExtract(country="IN", city="Hyderabad"), "test")
    asked: list[str] = []

    async def fake_run_batched(task_id, shape, specs):
        asked.extend(s.input for s in specs)
        return (
            [
                make_batch_result(
                    task_id,
                    s,
                    model="gpt-5-nano",
                    text='{"places": [{"country": "IN", "region": "", "city": "Bengaluru"}], "remote": false}'
                    if s.input == "Bengaluru"
                    else '{"places": [{"country": "IN", "region": "", "city": ""}], "remote": false}',
                    error=None,
                )
                for s in specs
            ],
            SimpleNamespace(model="gpt-5-nano"),
        )

    monkeypatch.setattr("tasks.derivations.sweep.run_batched", fake_run_batched)
    task = db.query_one(
        "INSERT INTO tasks (kind, payload, status) VALUES ('classify_locations', '{}', 'running') RETURNING id"
    )
    await locations.LOCATIONS.handle(task["id"], {})
    assert sorted(asked) == ["Bengaluru", "India"]
    rows = {r["text"]: r for r in db.query("SELECT * FROM locations ORDER BY text")}
    assert rows["Bengaluru"]["city"] == "Bengaluru" and rows["Bengaluru"]["country"] == "IN"
    assert rows["India"]["country"] == "IN" and rows["India"]["city"] is None
    assert rows["Hyderabad"]["model"] == "test"


def test_a_place_without_a_country_is_stored_empty():
    locations.store("EMEA", locations.LocationExtract(region="CA", city="Somewhere"), "test")
    row = db.query_one("SELECT * FROM locations WHERE text = 'EMEA'")
    assert row["country"] is None and row["region"] is None and row["city"] is None


def test_a_bare_state_or_province_code_is_a_table_lookup_not_a_judgment():
    locations.store("CA", locations.LocationExtract(country="CA", city="Canada"), "gpt-5-nano")
    locations.store("in", locations.LocationExtract(country="IN"), "gpt-5-nano")
    locations.store("ON", locations.LocationExtract(country="US", region="ON"), "gpt-5-nano")
    rows = {r["text"]: r for r in db.query("SELECT * FROM locations")}
    assert (rows["CA"]["country"], rows["CA"]["region"], rows["CA"]["city"]) == ("US", "CA", None)
    assert (rows["in"]["country"], rows["in"]["region"]) == ("US", "IN")
    assert (rows["ON"]["country"], rows["ON"]["region"]) == ("CA", "ON")


def test_admin_locations_is_a_connection_over_what_the_filters_keep(client, admin_headers):
    for i in range(5):
        locations.store(f"Town {i}", locations.LocationExtract(country="US", city=f"Town {i}"), "t")
    locations.store("Nowhere", locations.LocationExtract(), "t")
    page = client.get("/v1/admin/locations", params={"first": 4}, headers=admin_headers).json()
    assert len(page["nodes"]) == 4 and page["page_info"]["has_next_page"] is True
    assert page["total_count"] == 6 and page["total_all"] == 6 and page["filters"] == {}
    rest = client.get(
        "/v1/admin/locations",
        params={"first": 4, "after": page["page_info"]["end_cursor"]},
        headers=admin_headers,
    ).json()
    assert len(rest["nodes"]) == 2 and rest["page_info"]["has_next_page"] is False
    assert {r["text"] for r in page["nodes"]} | {r["text"] for r in rest["nodes"]} == {
        *(f"Town {i}" for i in range(5)),
        "Nowhere",
    }
    unplaced = client.get(
        "/v1/admin/locations", params={"first": 10, "unplaced": "true"}, headers=admin_headers
    ).json()
    assert [r["text"] for r in unplaced["nodes"]] == ["Nowhere"]
    assert unplaced["total_count"] == 1 and unplaced["total_all"] == 6
    assert unplaced["unplaced_count"] == 1
    assert unplaced["filters"] == {"unplaced": ["true"]} and unplaced["filterable"] == [
        "q",
        "unplaced",
    ]


def test_an_administrator_places_a_string_that_holds_a_slash(client, admin_headers):
    placed = client.put(
        "/v1/admin/locations/NYC%2FSF",
        json={"country": "US", "region": "NY"},
        headers=admin_headers,
    )
    assert placed.status_code == 200, placed.text
    assert placed.json()["text"] == "NYC/SF" and placed.json()["model"] == "admin"
    row = db.query_one("SELECT country, region FROM locations WHERE text = 'NYC/SF'")
    assert (row["country"], row["region"]) == ("US", "NY")


def test_a_cursor_from_another_location_query_is_refused(client, admin_headers):
    for i in range(3):
        locations.store(f"Town {i}", locations.LocationExtract(country="US"), "t")
    page = client.get("/v1/admin/locations", params={"first": 1}, headers=admin_headers).json()
    other = client.get(
        "/v1/admin/locations",
        params={"first": 1, "unplaced": "true", "after": page["page_info"]["end_cursor"]},
        headers=admin_headers,
    )
    assert other.status_code == 400
    assert other.json()["detail"]["code"] == "INVALID_CURSOR"


def test_unplaced_strings_are_worked_by_the_open_postings_they_hold_back(client, admin_headers):
    for text in ("Multiple locations", "EMEA", "Somewhere"):
        locations.store(text, locations.LocationExtract(), "t")
    locations.store("Austin, TX", locations.LocationExtract(country="US", region="TX"), "t")
    insert_job("src-un", "https://x.test/u1", locations=["EMEA"])
    insert_job("src-un", "https://x.test/u2", locations=["EMEA", "Austin, TX"])
    insert_job("src-un", "https://x.test/u3", locations=["Multiple locations"])
    # A posting that is no longer listed holds nothing back.
    insert_job("src-un", "https://x.test/u4", locations=["Somewhere"], active=False)
    first = client.get(
        "/v1/admin/locations", params={"first": 2, "unplaced": "true"}, headers=admin_headers
    ).json()
    assert [(r["text"], r["open_postings"]) for r in first["nodes"]] == [
        ("EMEA", 2),
        ("Multiple locations", 1),
    ]
    assert first["unplaced_count"] == 3 and first["unplaced_open_postings"] == 3
    rest = client.get(
        "/v1/admin/locations",
        params={"first": 2, "unplaced": "true", "after": first["page_info"]["end_cursor"]},
        headers=admin_headers,
    ).json()
    assert [(r["text"], r["open_postings"]) for r in rest["nodes"]] == [("Somewhere", 0)]
    assert rest["page_info"]["has_next_page"] is False


def test_a_string_naming_several_places_matches_on_any_of_them(client, user_headers):
    uid = user_id_for_subject("test-user")
    both = insert_job("src-mp", "https://x.test/mp1", locations=["New York, London"])
    abroad = insert_job("src-mp", "https://x.test/mp2", locations=["London, Singapore"])
    pass_closed_check("https://x.test/mp1")
    pass_closed_check("https://x.test/mp2")
    subscribe(uid, "src-mp")
    P = locations.Place
    locations.store(
        "New York, London",
        locations.LocationExtract(
            places=[P(country="US", region="NY", city="New York"), P(country="GB", city="London")]
        ),
        "t",
    )
    locations.store(
        "London, Singapore",
        locations.LocationExtract(places=[P(country="GB", city="London"), P(country="SG")]),
        "t",
    )
    locations.store("United States", locations.LocationExtract(country="US"), "t")
    locations.store("UK", locations.LocationExtract(country="GB"), "t")
    locations.store(
        "United States and Canada",
        locations.LocationExtract(places=[P(country="US"), P(country="CA")]),
        "t",
    )
    row = db.query_one(
        "SELECT country, city, places FROM locations WHERE text = 'New York, London'"
    )
    assert (row["country"], row["city"]) == ("US", "New York") and len(row["places"]) == 2

    assert _board(client, user_headers, "src-mp") == {both, abroad}
    _criteria(client, user_headers, ["UK"])
    assert _board(client, user_headers, "src-mp") == set()
    r = client.put(
        "/v1/user/settings",
        json={"criteria": {"excluded_locations": [], "included_locations": ["United States"]}},
        headers=user_headers,
    )
    assert r.status_code == 200
    assert _board(client, user_headers, "src-mp") == {both}
    r = client.put(
        "/v1/user/settings",
        json={"criteria": {"included_locations": ["United States and Canada"]}},
        headers=user_headers,
    )
    assert r.status_code == 200 and _board(client, user_headers, "src-mp") == {both}


@pytest.mark.asyncio
async def test_a_reclassify_cycle_re_asks_every_model_row_and_keeps_hand_corrections(monkeypatch):
    locations.store("Golden", locations.LocationExtract(), "gpt-5-nano")
    locations.store("EMEA", locations.LocationExtract(), "admin")
    asked: list[str] = []

    async def fake_run_batched(task_id, shape, specs):
        asked.extend(s.input for s in specs)
        return (
            [
                make_batch_result(
                    task_id,
                    s,
                    model="gpt-5-nano",
                    text='{"places": [{"country": "US", "region": "CO", "city": "Golden"}], "remote": false}',
                    error=None,
                )
                for s in specs
            ],
            SimpleNamespace(model="gpt-5-nano"),
        )

    monkeypatch.setattr("tasks.derivations.sweep.run_batched", fake_run_batched)
    task = db.query_one(
        "INSERT INTO tasks (kind, payload, status) VALUES ('classify_locations', '{}', 'running') RETURNING id"
    )
    await locations.LOCATIONS.handle(task["id"], {"reclassify": True})
    assert asked == ["Golden"]
    row = db.query_one("SELECT country, region, city, places FROM locations WHERE text = 'Golden'")
    assert (row["country"], row["region"], row["city"]) == ("US", "CO", "Golden")
    assert row["places"] == [{"country": "US", "region": "CO", "city": "Golden"}]


def test_an_untouched_board_row_obeys_the_verdicts_too(client, user_headers):
    """The untouched branch re-checked the criteria and nothing else, so a
    filter that later rejected a posting could not remove the row the
    earlier pass had materialised: 614 such rows on 2026-09-07, one of
    them a founding-engineer role luna had just called lead-level."""
    uid = user_id_for_subject("test-user")
    kept = insert_job("src-ver", "https://x.test/ver1", locations=["Austin, TX"])
    rejected = insert_job("src-ver", "https://x.test/ver2", locations=["Austin, TX"])
    rejected_but_applied = insert_job("src-ver", "https://x.test/ver3", locations=["Austin, TX"])
    for url in ("https://x.test/ver1", "https://x.test/ver2", "https://x.test/ver3"):
        pass_closed_check(url)
    subscribe(uid, "src-ver")
    flt = make_filter(uid, name="strict")
    make_verdict("https://x.test/ver1", "custom", "passed", prompt_hash=flt["prompt_hash"])
    for url in ("https://x.test/ver2", "https://x.test/ver3"):
        make_verdict(url, "custom", "passed", prompt_hash=flt["prompt_hash"])
    for jid in (kept, rejected, rejected_but_applied):
        db.execute(
            "INSERT INTO user_jobs (user_id, job_id) VALUES (%s, %s) ON CONFLICT DO NOTHING",
            (uid, jid),
        )
    db.execute(
        "UPDATE user_jobs SET status = 'Applied' WHERE user_id = %s AND job_id = %s",
        (uid, rejected_but_applied),
    )
    assert _board(client, user_headers, "src-ver") == {kept, rejected, rejected_but_applied}
    # A later re-judgement rejects two of them.
    for url in ("https://x.test/ver2", "https://x.test/ver3"):
        make_verdict(url, "custom", "rejected", prompt_hash=flt["prompt_hash"])
    assert _board(client, user_headers, "src-ver") == {kept, rejected_but_applied}


def test_a_materialised_board_row_obeys_the_criteria_and_an_acted_on_row_does_not(
    client, user_headers
):
    """The worker writes an empty board row for every passing posting; that
    row is not a decision, so the person's location and date criteria still
    apply to it. A status, a note or a date applied is a decision and wins."""
    uid = user_id_for_subject("test-user")
    sg = insert_job("src-mat", "https://x.test/mat1", locations=["Singapore"])
    sg_applied = insert_job("src-mat", "https://x.test/mat2", locations=["Singapore"])
    us = insert_job("src-mat", "https://x.test/mat3", locations=["Austin, TX"])
    for url in ("https://x.test/mat1", "https://x.test/mat2", "https://x.test/mat3"):
        pass_closed_check(url)
    subscribe(uid, "src-mat")
    for jid in (sg, sg_applied, us):
        db.execute(
            "INSERT INTO user_jobs (user_id, job_id) VALUES (%s, %s) ON CONFLICT DO NOTHING",
            (uid, jid),
        )
    db.execute(
        "UPDATE user_jobs SET status = 'Applied' WHERE user_id = %s AND job_id = %s",
        (uid, sg_applied),
    )
    locations.store("Singapore", locations.LocationExtract(country="SG", city="Singapore"), "t")
    locations.store(
        "Austin, TX", locations.LocationExtract(country="US", region="TX", city="Austin"), "t"
    )
    locations.store("United States", locations.LocationExtract(country="US"), "t")

    assert _board(client, user_headers, "src-mat") == {sg, sg_applied, us}
    r = client.put(
        "/v1/user/settings",
        json={"criteria": {"included_locations": ["United States"]}},
        headers=user_headers,
    )
    assert r.status_code == 200, r.text
    assert _board(client, user_headers, "src-mat") == {sg_applied, us}
