import json

import pytest

from api import db
from tests.client_support import client as client
from tests.client_support import user_headers as user_headers
from tests.factories import f as f
from tests.factories import user_id_for_subject


@pytest.mark.parametrize("field,value", [("locations", "Toronto"), ("terms", "internship")])
def test_array_backed_posting_fields_support_text_and_empty_filters(
    client, user_headers, f, field, value
):
    uid = user_id_for_subject("test-user")
    matching = f.make_job()
    empty = f.make_job()
    db.execute(f"UPDATE jobs SET {field}=%s WHERE id=%s", ([value], matching))
    for jid in [matching, empty]:
        db.execute(
            "INSERT INTO user_jobs(user_id,job_id,status) VALUES (%s,%s,'saved')", (uid, jid)
        )
    for rule, expected in [
        ({"field": field, "operator": "contains", "value": value}, matching),
        ({"field": field, "operator": "is_empty"}, empty),
    ]:
        response = client.get(
            "/v1/user/jobs",
            headers=user_headers,
            params={"column_filters": json.dumps([rule]), "with_total": "true"},
        )
        assert response.status_code == 200
        assert response.json()["total"] == 1
        assert [row["job_id"] for row in response.json()["rows"]] == [expected]


@pytest.mark.parametrize(
    "rule",
    [
        {"field": "company", "operator": "contains", "value": "Acme"},
        {"field": "date_applied", "operator": "is_empty"},
        {"field": "comp_max", "operator": "gte", "value": "150000"},
    ],
)
def test_board_echoes_supported_typed_filters(client, user_headers, rule):
    rules = [rule]
    if rule["field"] == "comp_max":
        rules += [
            {"field": "comp_currency", "operator": "equals", "value": "USD"},
            {"field": "comp_period", "operator": "equals", "value": "year"},
        ]
    response = client.get(
        "/v1/user/jobs",
        headers=user_headers,
        params={"column_filters": json.dumps(rules), "with_total": "true"},
    )
    assert response.status_code == 200
    assert response.json()["column_filters"] == [
        dict(rule, value=rule.get("value")) for rule in rules
    ]
    assert any(field["key"] == rule["field"] for field in response.json()["filter_fields"])


@pytest.mark.parametrize(
    "rules",
    [
        [{"field": "company; DROP TABLE jobs", "operator": "equals", "value": "x"}],
        [{"field": "company", "operator": "gte", "value": "x"}],
        [{"field": "added_at", "operator": "gte", "value": "yesterday"}],
        [{"field": "comp_max", "operator": "gte", "value": "NaN"}],
        [{"field": "comp_max", "operator": "gte", "value": "150000"}],
    ],
)
def test_invalid_filters_are_rejected_not_silently_ignored(client, user_headers, rules):
    response = client.get(
        "/v1/user/jobs", headers=user_headers, params={"column_filters": json.dumps(rules)}
    )
    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "INVALID_COLUMN_FILTER"


@pytest.mark.parametrize("period", ["year", "yearly"])
def test_a_pay_minimum_matches_a_yearly_posting(client, user_headers, f, period):
    """job_comp stores 'yearly'; the board's form sends 'year'. Both must reach
    it, and an hourly posting above the number must not."""
    uid = user_id_for_subject("test-user")
    yearly = f.make_job(url="https://example.com/yearly")
    hourly = f.make_job(url="https://example.com/hourly")
    f.make_comp(
        "https://example.com/yearly", comp_max=150000, comp_currency="USD", comp_period="yearly"
    )
    f.make_comp(
        "https://example.com/hourly", comp_max=200000, comp_currency="USD", comp_period="hourly"
    )
    for jid in [yearly, hourly]:
        db.execute(
            "INSERT INTO user_jobs (user_id,job_id,status) VALUES (%s,%s,'saved')", (uid, jid)
        )
    rules = [
        {"field": "comp_max", "operator": "gte", "value": "140000"},
        {"field": "comp_currency", "operator": "equals", "value": "USD"},
        {"field": "comp_period", "operator": "equals", "value": period},
    ]
    response = client.get(
        "/v1/user/jobs",
        headers=user_headers,
        params={"column_filters": json.dumps(rules), "with_total": "true"},
    )
    assert response.status_code == 200
    assert [row["job_id"] for row in response.json()["rows"]] == [yearly]


def test_column_filters_apply_before_pagination_and_totals(client, user_headers, f):
    uid = user_id_for_subject("test-user")
    for company in ["Acme", "Other", "Acme"]:
        jid = f.make_job(company=company)
        db.execute(
            "INSERT INTO user_jobs (user_id,job_id,status) VALUES (%s,%s,'saved')", (uid, jid)
        )
    response = client.get(
        "/v1/user/jobs",
        headers=user_headers,
        params={
            "limit": 1,
            "with_total": "true",
            "column_filters": json.dumps(
                [{"field": "company", "operator": "equals", "value": "Acme"}]
            ),
        },
    )
    assert response.status_code == 200
    assert response.json()["total"] == 2
    assert len(response.json()["rows"]) == 1
    assert response.json()["rows"][0]["company"] == "Acme"


@pytest.mark.parametrize(
    ("operator", "value", "expected"),
    [
        ("contains", "100%_", ["100%_ Inc"]),
        ("not_contains", "Acme", ["100%_ Inc", "100XX Inc"]),
        ("not_equals", "Acme", ["100%_ Inc", "100XX Inc"]),
        ("is_empty", None, ["", "   "]),
    ],
)
def test_text_filters_keep_literal_wildcards_and_explicit_empty_semantics(
    client, user_headers, f, operator, value, expected
):
    uid = user_id_for_subject("test-user")
    for company in ["100%_ Inc", "100XX Inc", "Acme", "", "   "]:
        jid = f.make_job(company=company)
        db.execute(
            "INSERT INTO user_jobs (user_id,job_id,status) VALUES (%s,%s,'saved')", (uid, jid)
        )
    response = client.get(
        "/v1/user/jobs",
        headers=user_headers,
        params={
            "column_filters": json.dumps(
                [{"field": "company", "operator": operator, "value": value}]
            )
        },
    )
    assert response.status_code == 200
    actual = [row["company"] for row in response.json()["rows"]]
    assert len(actual) == len(expected)
    assert set(actual) == set(expected)


def test_private_column_predicates_cannot_read_another_users_notes(client, user_headers, f):
    uid = user_id_for_subject("test-user")
    other = db.query_one(
        "INSERT INTO users (sub,email) VALUES ('other-filter-user','other@example.test') RETURNING id"
    )["id"]
    jid = f.make_job(company="Acme")
    db.execute(
        "INSERT INTO user_jobs (user_id,job_id,status,notes) VALUES (%s,%s,'saved','mine'), (%s,%s,'saved','private')",
        (uid, jid, other, jid),
    )
    for value, count in [("private", 0), ("mine", 1)]:
        response = client.get(
            "/v1/user/jobs",
            headers=user_headers,
            params={
                "column_filters": json.dumps(
                    [{"field": "notes", "operator": "contains", "value": value}]
                ),
                "with_total": "true",
            },
        )
        assert response.status_code == 200
        assert response.json()["total"] == count


def _board_job(f, company: str, locations: list[str]) -> int:
    jid = f.make_job(company=company)
    db.execute("UPDATE jobs SET locations=%s WHERE id=%s", (locations, jid))
    db.execute(
        "INSERT INTO user_jobs(user_id,job_id,status) VALUES (%s,%s,'saved')",
        (user_id_for_subject("test-user"), jid),
    )
    return jid


def _place(text: str, places: list[dict], remote: bool = False) -> None:
    db.execute(
        "INSERT INTO locations (text, country, remote, places) VALUES (%s,%s,%s,%s)",
        (text, places[0]["country"] if places else None, remote, json.dumps(places)),
    )


@pytest.fixture
def placed_board(f):
    _place("San Francisco, CA", [{"country": "US", "region": "CA", "city": "San Francisco"}])
    _place("NYC", [{"country": "US", "region": "NY", "city": "New York"}])
    _place("London", [{"country": "GB", "region": None, "city": "London"}])
    _place("Remote (Canada)", [{"country": "CA", "region": None, "city": None}], remote=True)
    return {
        "sf": _board_job(f, "Acme", ["San Francisco, CA"]),
        "ny": _board_job(f, "acme ", ["NYC", "London"]),
        "london": _board_job(f, "Globex", ["London"]),
        "remote": _board_job(f, "Initech", ["Remote (Canada)"]),
        "unclassified": _board_job(f, "Hooli", ["Somewhere new"]),
    }


def _ids(client, user_headers, rules) -> set[int]:
    response = client.get(
        "/v1/user/jobs", headers=user_headers, params={"column_filters": json.dumps(rules)}
    )
    assert response.status_code == 200, response.text
    return {row["job_id"] for row in response.json()["rows"]}


@pytest.mark.parametrize(
    ("operator", "picks", "expected"),
    [
        # A country takes every region and city in it; picks OR together.
        ("any_of", ["US"], {"sf", "ny"}),
        ("any_of", ["US/CA", "remote"], {"sf", "remote"}),
        ("any_of", ["GB//London"], {"ny", "london"}),
        ("any_of", ["us/ny/New York"], {"ny"}),
        # Excluded: any matching location hides the posting; a location not
        # yet classified has nothing to match.
        ("none_of", ["GB"], {"sf", "remote", "unclassified"}),
    ],
)
def test_place_filter_matches_classified_places(
    client, user_headers, placed_board, operator, picks, expected
):
    rules = [{"field": "place", "operator": operator, "value": json.dumps(picks)}]
    assert _ids(client, user_headers, rules) == {placed_board[k] for k in expected}


def test_place_and_company_conditions_combine_with_and(client, user_headers, placed_board):
    rules = [
        {"field": "place", "operator": "any_of", "value": json.dumps(["US", "GB"])},
        {"field": "company", "operator": "any_of", "value": json.dumps(["ACME"])},
    ]
    assert _ids(client, user_headers, rules) == {placed_board["sf"], placed_board["ny"]}
    rules[1]["operator"] = "none_of"
    assert _ids(client, user_headers, rules) == {placed_board["london"]}


def test_facets_count_places_and_companies_without_their_own_condition(
    client, user_headers, placed_board
):
    rules = [{"field": "place", "operator": "any_of", "value": json.dumps(["US/CA"])}]
    response = client.get(
        "/v1/user/jobs",
        headers=user_headers,
        params={"column_filters": json.dumps(rules), "with_facets": "true"},
    )
    assert response.status_code == 200
    facets = response.json()["facets"]
    place = {item["value"]: item["count"] for item in facets["place"]}
    # The place pick does not narrow its own facet.
    assert place["US"] == 2
    assert place["US/CA"] == 1
    assert place["US/NY/New York"] == 1
    assert place["GB"] == 2
    assert place["GB//London"] == 2
    assert place["remote"] == 1
    assert "GB/" not in place
    # It does narrow the company facet: only the SF row is left.
    assert {item["value"]: item["count"] for item in facets["company"]} == {"Acme": 1}


@pytest.mark.parametrize(
    "rule",
    [
        {"field": "place", "operator": "any_of", "value": "US"},
        {"field": "place", "operator": "any_of", "value": json.dumps([])},
        {"field": "place", "operator": "any_of", "value": json.dumps(["Atlantis"])},
        {"field": "place", "operator": "contains", "value": "US"},
        {"field": "company", "operator": "any_of", "value": json.dumps([""])},
    ],
)
def test_malformed_list_conditions_are_refused(client, user_headers, rule):
    response = client.get(
        "/v1/user/jobs", headers=user_headers, params={"column_filters": json.dumps([rule])}
    )
    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "INVALID_COLUMN_FILTER"
