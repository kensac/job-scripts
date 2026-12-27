from __future__ import annotations

import datetime
import json

import pytest

from api import db
from tests.client_support import admin_headers as admin_headers
from tests.client_support import client as client
from tests.job_board_support import LIKE_LITERALS
from tests.managed_board_support import published_board


@pytest.fixture(autouse=True)
def _lists_served(set_config):
    """The instance serves its published lists; off is its own test."""
    set_config("public_job_lists_enabled", True)


def test_an_instance_that_serves_no_lists_refuses_every_public_route(
    client, set_config, admin_headers
):
    """Off is the default: a published board's list, its postings and its
    forms are refused as an instance state, and nothing is stored."""
    set_config("public_job_lists_enabled", False)
    board = published_board()
    job_id = _job(board, 1, datetime.datetime.now(datetime.UTC))
    feedback = {"message": "Please add more data roles to this list."}
    report = {"kind": "closed", "message": ""}
    for response in (
        client.get("/v1/public/job-lists"),
        client.get("/v1/public/job-lists/engineering"),
        client.get(f"/v1/public/job-lists/engineering/jobs/{job_id}"),
        client.post("/v1/public/job-lists/engineering/feedback", json=feedback),
        client.post(f"/v1/public/job-lists/engineering/jobs/{job_id}/report", json=report),
    ):
        assert response.status_code == 404
        assert response.json()["detail"]["code"] == "PUBLIC_LISTS_OFF"
        assert response.headers["cache-control"] == "no-store"
    assert db.query_one("SELECT count(*) AS n FROM job_list_feedback")["n"] == 0
    assert db.query_one("SELECT count(*) AS n FROM reports")["n"] == 0
    listed = client.get("/v1/admin/managed-boards", headers=admin_headers).json()
    assert listed["public_lists_enabled"] is False
    assert [b["published"] for b in listed["boards"]] == [True]

    set_config("public_job_lists_enabled", True)
    assert client.get("/v1/public/job-lists/engineering").status_code == 200
    assert client.get("/v1/admin/managed-boards", headers=admin_headers).json()[
        "public_lists_enabled"
    ]


@pytest.mark.parametrize(
    "query,expected",
    [
        ({"location": "Toronto"}, [2]),
        ({"remote": "true"}, [2]),
        ({"min_comp": "140000", "comp_currency": "USD", "comp_period": "year"}, [1]),
        ({"min_comp": "140000", "comp_currency": "CAD", "comp_period": "year"}, [2]),
        ({"min_comp": "140000", "comp_currency": "USD", "comp_period": "yearly"}, [1]),
        ({"min_comp": "140000", "comp_currency": "USD", "comp_period": "hourly"}, []),
        ({"location": "missing"}, []),
    ],
)
def test_public_discovery_filters_apply_before_pagination(client, query, expected):
    board = published_board()
    now = datetime.datetime.now(datetime.UTC)
    ids = [_job(board, i, now) for i in range(1, 4)]
    db.execute("UPDATE jobs SET locations=ARRAY['Toronto Remote'] WHERE id=%s", (ids[1],))
    db.execute(
        "UPDATE job_comp SET comp_currency='CAD' FROM jobs WHERE jobs.url = job_comp.url "
        "AND jobs.id=%s",
        (ids[1],),
    )
    db.execute(
        "UPDATE job_comp SET comp_max=NULL FROM jobs WHERE jobs.url = job_comp.url AND jobs.id=%s",
        (ids[2],),
    )
    db.execute(
        "INSERT INTO locations (text, remote) VALUES ('Toronto Remote', true), ('New York', false)"
    )
    result = client.get("/v1/public/job-lists/engineering", params={**query, "limit": 1})
    assert result.status_code == 200
    body = result.json()
    assert [j["job_id"] for j in body["jobs"]] == [ids[i - 1] for i in expected]
    assert body["matched_count"] == len(expected)
    assert body["job_count"] == 3
    assert not body["has_more"]


def test_public_hide_restricted_drops_only_a_latest_clearance_rejection(client, set_config):
    set_config("clearance_check_enabled", True)
    board = published_board()
    now = datetime.datetime.now(datetime.UTC)
    ids = [_job(board, i, now) for i in range(1, 4)]
    url = "https://boards.greenhouse.io/example/jobs/{}"
    # 1: rejected then passed (latest wins), 2: rejected, 3: no verdict.
    for index, status in [(1, "rejected"), (1, "passed"), (2, "rejected")]:
        db.execute(
            "INSERT INTO ai_queries (url, check_type, status) VALUES (%s, 'clearance', %s)",
            (url.format(index), status),
        )
    shown = client.get("/v1/public/job-lists/engineering", params={"hide_restricted": "true"})
    assert shown.status_code == 200
    assert sorted(j["job_id"] for j in shown.json()["jobs"]) == [ids[0], ids[2]]
    assert shown.json()["matched_count"] == 2
    every = client.get("/v1/public/job-lists/engineering")
    assert every.json()["matched_count"] == 3
    # An instance that does not apply the check has no restriction to drop.
    set_config("clearance_check_enabled", False)
    unapplied = client.get("/v1/public/job-lists/engineering", params={"hide_restricted": "true"})
    assert unapplied.json()["matched_count"] == 3


def test_public_compensation_filter_requires_units(client):
    published_board()
    response = client.get("/v1/public/job-lists/engineering?min_comp=100000")
    assert response.status_code == 422


@pytest.mark.parametrize("amount", ["invalid", "-1", "100000001"])
def test_public_compensation_filter_rejects_invalid_amount(client, amount):
    published_board()
    response = client.get(
        "/v1/public/job-lists/engineering",
        params={"min_comp": amount, "comp_currency": "USD", "comp_period": "year"},
    )
    assert response.status_code == 422


def _job(
    board_id: int,
    index: int,
    sort_at: datetime.datetime,
    *,
    company: str | None = None,
    title: str | None = None,
    terms: list[str] | None = None,
    comp_max: int | None = 150000,
    date_posted: datetime.datetime | None = None,
) -> int:
    url = f"https://boards.greenhouse.io/example/jobs/{index}"
    job = db.query_one(
        "INSERT INTO jobs "
        "(url, raw_url, company, title, locations, terms, source, active, date_posted, "
        "created_at) "
        "VALUES (%s, 'private-raw-url', %s, %s, ARRAY['New York'], %s, "
        "'public-test', true, %s, %s) "
        "RETURNING id",
        (
            url,
            company or f"Company {index}",
            title or f"Role {index}",
            terms or ["full-time"],
            date_posted if date_posted is not None else sort_at,
            sort_at,
        ),
    )
    assert job is not None
    db.execute(
        "INSERT INTO job_comp (url, comp_min, comp_max, comp_currency, comp_period, comp_basis, "
        "comp_text) VALUES (%s, 100000, %s, 'USD', 'yearly', 'base', '$100k-$150k')",
        (url, comp_max),
    )
    db.execute(
        "INSERT INTO managed_board_jobs (managed_board_id, job_id, sort_at) VALUES (%s, %s, %s)",
        (board_id, job["id"], sort_at),
    )
    return job["id"]


def test_public_index_requires_no_auth_and_does_not_provision(client):
    published_board()
    before = db.query_one("SELECT count(*) AS n FROM users")
    assert before is not None

    response = client.get("/v1/public/job-lists")

    assert response.status_code == 200
    assert response.json()["job_lists"][0]["slug"] == "engineering"
    after = db.query_one("SELECT count(*) AS n FROM users")
    assert after is not None and after["n"] == before["n"]


def test_public_detail_allowlists_fields_and_paginates_stably(client):
    board_id = published_board()
    db.execute(
        "INSERT INTO sources (name, listings_url) VALUES ('public-test', 'https://example.com')"
    )
    instant = datetime.datetime(2026, 9, 11, 12, tzinfo=datetime.UTC)
    for index in range(1, 4):
        _job(board_id, index, instant)

    first = client.get("/v1/public/job-lists/engineering?limit=2")
    assert first.status_code == 200
    body = first.json()
    assert [job["title"] for job in body["jobs"]] == ["Role 3", "Role 2"]
    assert body["job_count"] == 3 and body["has_more"] is True
    assert set(body["jobs"][0]) == {
        "job_id",
        "company",
        "title",
        "locations",
        "terms",
        "ats",
        "date_posted",
        "added_at",
        "active",
        "closed_verdict",
        "compensation",
        "url",
    }
    serialized = first.text
    assert body["jobs"][0]["terms"] == ["full-time"]
    assert "public-test" not in serialized
    assert body["jobs"][0]["ats"] == "greenhouse"
    assert "private-raw-url" not in serialized

    second = client.get(
        "/v1/public/job-lists/engineering", params={"limit": 2, "cursor": body["next_cursor"]}
    )
    assert second.status_code == 200
    assert [job["title"] for job in second.json()["jobs"]] == ["Role 1"]
    assert second.json()["next_cursor"] is None and second.json()["has_more"] is False


def test_unknown_and_unpublished_have_identical_refusals(client):
    board_id = published_board()
    unknown = client.get("/v1/public/job-lists/missing")
    db.execute("UPDATE managed_boards SET published = false WHERE id = %s", (board_id,))
    unpublished = client.get("/v1/public/job-lists/engineering")

    assert unknown.status_code == unpublished.status_code == 404
    assert (
        unknown.json()
        == unpublished.json()
        == {"detail": {"code": "NOT_FOUND", "message": "unknown job list"}}
    )
    assert unknown.headers["cache-control"] == unpublished.headers["cache-control"] == "no-store"


def test_public_etags_revalidate(client):
    published_board()
    first = client.get("/v1/public/job-lists")
    cached = client.get("/v1/public/job-lists", headers={"If-None-Match": first.headers["etag"]})

    assert first.headers["cache-control"] == "public, max-age=0, must-revalidate"
    assert cached.status_code == 304 and cached.content == b""
    weakened = client.get(
        "/v1/public/job-lists", headers={"If-None-Match": f'"other", W/{first.headers["etag"]}'}
    )
    assert weakened.status_code == 304


def test_the_credit_is_absent_until_both_halves_are_set(client, set_config):
    published_board()
    assert client.get("/v1/public/job-lists").json()["credit"] is None
    assert client.get("/v1/public/job-lists/engineering").json()["credit"] is None

    set_config("public_lists_credit", "Run by an example")
    assert client.get("/v1/public/job-lists").json()["credit"] is None

    set_config("public_lists_credit_url", "https://example.com/")
    credit = {"text": "Run by an example", "url": "https://example.com/"}
    assert client.get("/v1/public/job-lists").json()["credit"] == credit
    assert client.get("/v1/public/job-lists/engineering").json()["credit"] == credit


def test_changing_the_credit_is_not_answered_with_a_304(client, set_config):
    published_board()
    paths = ("/v1/public/job-lists", "/v1/public/job-lists/engineering")
    etags = {path: client.get(path).headers["etag"] for path in paths}

    set_config("public_lists_credit", "Run by an example")
    set_config("public_lists_credit_url", "https://example.com/")

    for path, etag in etags.items():
        fresh = client.get(path, headers={"If-None-Match": etag})
        assert fresh.status_code == 200
        assert fresh.json()["credit"]["text"] == "Run by an example"


def test_public_detail_rejects_malformed_cursor(client):
    published_board()
    response = client.get("/v1/public/job-lists/engineering?cursor=not-a-cursor")
    assert response.status_code == 400
    assert response.json()["detail"]["code"] == "INVALID_CURSOR"


def test_public_list_filters_before_keyset_pagination(client):
    board_id = published_board()
    db.execute(
        "INSERT INTO sources (name, listings_url) VALUES ('public-test', 'https://example.com')"
    )
    instant = datetime.datetime(2026, 9, 11, 12, tzinfo=datetime.UTC)
    _job(board_id, 1, instant, company="Beta", title="Designer", terms=["internship"])
    _job(board_id, 2, instant, company="Alpha", title="Engineer", terms=["full-time"])
    _job(board_id, 3, instant, company="Alpha", title="Engineering Intern", terms=["internship"])

    first = client.get(
        "/v1/public/job-lists/engineering",
        params={
            "sort": "company",
            "dir": "asc",
            "q": "engineer",
            "terms": "internship",
            "limit": 1,
        },
    )
    assert first.status_code == 200
    body = first.json()
    assert [row["title"] for row in body["jobs"]] == ["Engineering Intern"]
    assert body["has_more"] is False


def test_each_public_sort_has_stable_keyset_pagination(client):
    board_id = published_board()
    db.execute(
        "INSERT INTO sources (name, listings_url) VALUES ('public-test', 'https://example.com')"
    )
    instant = datetime.datetime(2026, 9, 11, 12, tzinfo=datetime.UTC)
    for index in range(1, 5):
        _job(
            board_id,
            index,
            instant + datetime.timedelta(minutes=index),
            company="Same",
            title="Same",
            comp_max=100000,
            date_posted=instant,
        )

    for sort in ("posted", "added", "company", "title", "comp"):
        seen: list[int] = []
        cursor = None
        while True:
            response = client.get(
                "/v1/public/job-lists/engineering",
                params={
                    "sort": sort,
                    "dir": "desc",
                    "limit": 2,
                    **({"cursor": cursor} if cursor else {}),
                },
            )
            assert response.status_code == 200
            body = response.json()
            seen.extend(row["job_id"] for row in body["jobs"])
            cursor = body["next_cursor"]
            if cursor is None:
                break
        assert len(seen) == len(set(seen)) == 4


def test_an_old_link_with_a_source_order_or_filter_still_opens(client):
    """The catalog source is not served, so nothing orders or filters on it;
    a link that asked for either opens the list in its default order rather
    than refusing, and its next page follows on."""
    board_id = published_board()
    db.execute(
        "INSERT INTO sources (name, listings_url) VALUES ('public-test', 'https://example.com')"
    )
    instant = datetime.datetime(2026, 9, 11, 12, tzinfo=datetime.UTC)
    for index in range(1, 4):
        _job(board_id, index, instant)

    old = {"sort": "source", "source": "public-test", "limit": 2}
    first = client.get("/v1/public/job-lists/engineering", params=old)
    assert first.status_code == 200
    assert [job["title"] for job in first.json()["jobs"]] == ["Role 3", "Role 2"]
    second = client.get(
        "/v1/public/job-lists/engineering",
        params={**old, "cursor": first.json()["next_cursor"]},
    )
    assert second.status_code == 200
    assert [job["title"] for job in second.json()["jobs"]] == ["Role 1"]


def test_cursor_is_bound_to_sort_and_direction(client):
    board_id = published_board()
    db.execute(
        "INSERT INTO sources (name, listings_url) VALUES ('public-test', 'https://example.com')"
    )
    instant = datetime.datetime(2026, 9, 11, 12, tzinfo=datetime.UTC)
    _job(board_id, 1, instant)
    _job(board_id, 2, instant)
    first = client.get("/v1/public/job-lists/engineering", params={"limit": 1})
    cursor = first.json()["next_cursor"]

    wrong_sort = client.get(
        "/v1/public/job-lists/engineering", params={"sort": "company", "cursor": cursor}
    )
    wrong_direction = client.get(
        "/v1/public/job-lists/engineering", params={"dir": "asc", "cursor": cursor}
    )
    assert wrong_sort.status_code == wrong_direction.status_code == 400


def test_public_job_detail_is_projection_scoped_and_exposes_cached_content(client):
    board_id = published_board()
    db.execute(
        "INSERT INTO sources (name, listings_url) VALUES ('public-test', 'https://example.com')"
    )
    instant = datetime.datetime(2026, 9, 11, 12, tzinfo=datetime.UTC)
    included = _job(board_id, 1, instant)
    excluded = _job(board_id, 2, instant)
    db.execute(
        "DELETE FROM managed_board_jobs WHERE managed_board_id = %s AND job_id = %s",
        (board_id, excluded),
    )
    url = db.query_one("SELECT url FROM jobs WHERE id = %s", (included,))["url"]
    db.execute(
        "INSERT INTO page_fetches (url, status, method, content, created_at) "
        "VALUES (%s, 'passed', 'scraped', 'public description', %s)",
        (url, instant),
    )
    db.execute(
        "INSERT INTO ai_queries (url, check_type, status, created_at) "
        "VALUES (%s, 'closed', 'rejected', %s)",
        (url, instant),
    )

    detail = client.get(f"/v1/public/job-lists/engineering/jobs/{included}")
    missing = client.get(f"/v1/public/job-lists/engineering/jobs/{excluded}")
    assert detail.status_code == 200
    assert detail.json()["job"]["job_id"] == included
    assert detail.json()["job"]["closed_verdict"] == "closed"
    assert detail.json()["content"] == "public description"
    assert detail.json()["content_fetched_at"] == instant.isoformat().replace("+00:00", "Z")
    assert missing.status_code == 404
    assert "source" not in detail.json()["job"]
    for private_field in ("status", "date_applied", "notes", "recruiter", "documents", "hidden"):
        assert private_field not in detail.text


def test_public_place_and_company_picks_filter_and_count(client):
    board = published_board()
    now = datetime.datetime.now(datetime.UTC)
    ids = [_job(board, i, now - datetime.timedelta(minutes=i)) for i in range(1, 4)]
    for text, places, remote in [
        ("San Francisco, CA", [{"country": "US", "region": "CA", "city": "San Francisco"}], False),
        ("London", [{"country": "GB", "region": None, "city": "London"}], False),
        ("Remote", [], True),
    ]:
        db.execute(
            "INSERT INTO locations (text, remote, places) VALUES (%s, %s, %s)",
            (text, remote, json.dumps(places)),
        )
    for job_id, loc in zip(ids, ["San Francisco, CA", "London", "Remote"], strict=True):
        db.execute("UPDATE jobs SET locations=ARRAY[%s] WHERE id=%s", (loc, job_id))

    def shown(**params):
        body = client.get("/v1/public/job-lists/engineering", params=params).json()
        return [j["job_id"] for j in body["jobs"]], body

    assert shown(place="US")[0] == [ids[0]]
    assert shown(place=["US", "remote"])[0] == [ids[0], ids[2]]
    assert shown(not_place="GB")[0] == [ids[0], ids[2]]
    assert shown(company="company 2")[0] == [ids[1]]
    assert shown(not_company=["Company 1", "Company 3"])[0] == [ids[1]]
    picked, body = shown(place="US", with_facets="true")
    assert picked == [ids[0]]
    facets = body["facets"]
    # The place pick does not narrow its own counts; it narrows the others.
    assert {f["value"]: f["count"] for f in facets["place"]} == {
        "US": 1,
        "US/CA": 1,
        "US/CA/San Francisco": 1,
        "GB": 1,
        "GB//London": 1,
        "remote": 1,
    }
    assert facets["company"] == [{"value": "Company 1", "count": 1}]
    assert facets["terms"] == [{"value": "full-time", "count": 1}]
    assert shown()[1]["facets"] is None
    assert client.get("/v1/public/job-lists/engineering?place=nowhere").status_code == 422


def _requirements(
    job_id: int,
    *,
    sponsorship: str | None = None,
    clearance: str | None = None,
    citizenship: bool = False,
) -> None:
    db.execute(
        "INSERT INTO job_requirements (url, has_requirements, sponsorship, clearance, "
        "citizenship_required) SELECT url, true, %s, %s, %s FROM jobs WHERE id = %s",
        (sponsorship, clearance, citizenship, job_id),
    )


def test_public_sponsorship_and_clearance_picks_filter_and_count(client):
    """A posting that says nothing (no reading, or a reading with no answer) is
    "unstated": never counted as no sponsorship or as no clearance needed."""
    board = published_board()
    now = datetime.datetime.now(datetime.UTC)
    ids = [_job(board, i, now - datetime.timedelta(minutes=i)) for i in range(1, 7)]
    _requirements(ids[0], sponsorship="offered", clearance="none")
    _requirements(ids[1], sponsorship="not_offered", clearance="secret", citizenship=True)
    _requirements(ids[2], sponsorship="not_offered", citizenship=True)
    _requirements(ids[3])  # read, says nothing about either
    _requirements(ids[4], clearance="ts_sci")
    # ids[5] has no reading at all.

    def shown(**params):
        body = client.get("/v1/public/job-lists/engineering", params=params).json()
        return [j["job_id"] for j in body["jobs"]], body

    # An old link without either parameter shows the whole list.
    every, body = shown()
    assert every == ids and body["matched_count"] == 6
    assert shown(sponsorship="offered")[0] == [ids[0]]
    assert shown(sponsorship="unstated")[0] == [ids[3], ids[4], ids[5]]
    # The usual view: hide postings that say no sponsorship, keep the silent ones.
    assert shown(sponsorship=["offered", "unstated"])[0] == [ids[0], ids[3], ids[4], ids[5]]
    assert shown(clearance="required")[0] == [ids[1], ids[4]]
    assert shown(clearance="citizenship")[0] == [ids[2]]
    assert shown(clearance=["none", "unstated"])[0] == [ids[0], ids[3], ids[5]]

    picked, body = shown(sponsorship=["offered", "unstated"], with_facets="true")
    assert picked == [ids[0], ids[3], ids[4], ids[5]]
    facets = body["facets"]
    # The sponsorship pick does not narrow its own counts; it narrows clearance's.
    assert facets["sponsorship"] == [
        {"value": "offered", "count": 1},
        {"value": "unstated", "count": 3},
        {"value": "not_offered", "count": 2},
    ]
    assert facets["clearance"] == [
        {"value": "none", "count": 1},
        {"value": "unstated", "count": 2},
        {"value": "citizenship", "count": 0},
        {"value": "required", "count": 1},
    ]
    _, body = shown(clearance="required", with_facets="true")
    assert {f["value"]: f["count"] for f in body["facets"]["sponsorship"]} == {
        "offered": 0,
        "unstated": 1,
        "not_offered": 1,
    }
    assert body["facets"]["company"] == [
        {"value": "Company 2", "count": 1},
        {"value": "Company 5", "count": 1},
    ]
    # Each value's filter and its count agree, so the menu never promises a
    # number the pick does not show. "None needed" with citizenship counts as
    # citizenship, which is what the posting requires.
    _requirements(
        _job(board, 7, now - datetime.timedelta(minutes=7)), clearance="none", citizenship=True
    )
    _, body = shown(with_facets="true")
    for field in ("sponsorship", "clearance"):
        for facet in body["facets"][field]:
            assert len(shown(**{field: facet["value"]})[0]) == facet["count"]
    assert {f["value"]: f["count"] for f in body["facets"]["clearance"]}["citizenship"] == 2
    response = client.get("/v1/public/job-lists/engineering", params={"sponsorship": "maybe"})
    assert response.status_code == 422


def test_public_requirement_picks_change_the_etag(client):
    board = published_board()
    _job(board, 1, datetime.datetime.now(datetime.UTC))
    plain = client.get("/v1/public/job-lists/engineering").headers["etag"]
    picked = client.get(
        "/v1/public/job-lists/engineering", params={"sponsorship": "unstated"}
    ).headers["etag"]
    assert plain != picked


@pytest.mark.parametrize("search,literal,decoy", LIKE_LITERALS)
def test_public_search_matches_like_wildcards_literally(client, search, literal, decoy):
    board = published_board()
    now = datetime.datetime.now(datetime.UTC)
    hit = _job(board, 1, now, title=literal)
    _job(board, 2, now, title=decoy)
    body = client.get("/v1/public/job-lists/engineering", params={"q": search}).json()
    assert [j["job_id"] for j in body["jobs"]] == [hit]
    assert body["matched_count"] == 1
