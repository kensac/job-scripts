"""Harri board behavior over the profile and search calls Swig's portal
(harri.com/swig, brand 15214297) made on 2026-11-28, the search trimmed to
two rows and the keys read."""

from __future__ import annotations

import pytest

from core.fetching import boards
from core.fetching.boards.common import PartialPull
from core.fetching.boards.harri import harri_board_of, read_harri
from tests.fetching.boards.responses import BoardResponse

_URL = "https://gateway.harri.com/core/api/v1/profile/slug/swig"
_SEARCH = "https://gateway.harri.com/core/api/v1/harri_search/search_jobs"

_PROFILE = {
    "data": {
        "id": 15214297,
        "type": "brand",
        "career_portal_enabled": True,
        "private_career_portal_enabled": True,
        "is_archived": False,
    },
    "status_code": 200,
    "status": "SUCCESS",
}


def _job(job_id: int, title: str, alias: str, posted: str) -> dict:
    return {
        "id": job_id,
        "brand": {
            "id": 19310894,
            "name": "100125 - Swig Hurricane",
            "slug": "Swig-Hurricane-BO6X8btvNsBz",
            "external_business_name": "100125 - Swig Hurricane",
            "store_number": None,
        },
        "hecs": ["Fast Casual"],
        "cuisines": ["Swig Drinks"],
        "position": {"name": title, "brandName": "100125 - Swig Hurricane"},
        "locations": [
            {
                "city": "Hurricane",
                "state": "Utah",
                "street": "178 North 3400 West",
                "country": "United States",
                "country_code": "US",
                "formatted_address": "178 North 3400 West, Hurricane, Utah 84737, United States",
            }
        ],
        "createdTime": "2025-12-16T19:22:07Z",
        "publishTime": posted,
        "aliasPosition": alias,
        "compensation": {"code": "RANGE", "compensation_from": 13.0, "compensation_to": 17.0},
        "profileImageUUID": "d4cd8c8800e84ce0b769ba4db2b4863f",
    }


_SHIFT_LEAD = _job(2612409, "Shift Lead", "Shift Lead", "2026-11-28T18:55:00Z")
# A store can retitle a position; the portal links and shows its own title.
_TEAM_MEMBER = _job(2612407, "Team Member", "Daytime Team Member (AM/PM)", "2026-11-28T18:54:50Z")


def _search(rows: list[dict], hits: int) -> dict:
    return {"data": {"hits": hits, "results": rows}, "status_code": 200, "status": "SUCCESS"}


def _serve(monkeypatch, profile: dict, search: dict | None = None):
    asked: list[tuple[str, str, dict]] = []

    def get(url, **kw):
        asked.append(("GET", url, kw))
        return BoardResponse(profile)

    def post(url, **kw):
        asked.append(("POST", url, kw))
        return BoardResponse(search)

    monkeypatch.setattr(boards._session, "get", get)
    monkeypatch.setattr(boards._session, "post", post)
    return asked


def test_harri_names_the_brand_then_searches_it(monkeypatch):
    asked = _serve(monkeypatch, _PROFILE, _search([_SHIFT_LEAD, _TEAM_MEMBER], 2))
    lead, member = read_harri(_URL, "Swig")
    assert [(m, u) for m, u, _ in asked] == [("GET", _URL), ("POST", _SEARCH)]
    body = asked[1][2]["json"]
    assert body["brand_level_ids"] == [15214297]
    assert body["size"] == 10000
    assert body["start"] == 0
    assert lead.url == "https://harri.com/Swig-Hurricane-BO6X8btvNsBz/job/2612409-shift-lead"
    assert lead.company == "Swig"
    assert lead.locations == ["Hurricane, Utah, United States"]
    assert lead.date_posted == 1795892100
    assert member.title == "Daytime Team Member (AM/PM)"
    assert member.url == (
        "https://harri.com/Swig-Hurricane-BO6X8btvNsBz/job/2612407-daytime-team-member-am-pm"
    )
    assert member.raw is not None and member.raw["brand"]["name"] == "100125 - Swig Hurricane"


def test_harri_search_short_of_its_hits_is_partial(monkeypatch):
    # Asked past the window, the search answers no rows with the true count.
    _serve(monkeypatch, _PROFILE, _search([_SHIFT_LEAD], 2))
    with pytest.raises(PartialPull) as pulled:
        read_harri(_URL, "Swig")
    assert len(pulled.value.postings) == 1


def test_harri_store_without_a_portal_is_no_board(monkeypatch):
    # via313-cedar-park, a store's own slug, 2026-11-28.
    store = {"data": {**_PROFILE["data"], "id": 6536319, "career_portal_enabled": False}}
    asked = _serve(monkeypatch, store)
    with pytest.raises(ValueError, match="no Harri career portal"):
        read_harri(
            "https://gateway.harri.com/core/api/v1/profile/slug/via313-cedar-park", "Via 313"
        )
    assert len(asked) == 1


def test_harri_empty_portal_is_empty(monkeypatch):
    _serve(monkeypatch, _PROFILE, _search([], 0))
    assert read_harri(_URL, "Swig") == []


@pytest.mark.parametrize(
    ("url", "slug"),
    [
        # The portals the switched-off sources stored, 2026-11-28.
        ("https://harri.com/swig", "swig"),
        ("https://harri.com/Via313-careers", "via313-careers"),
        ("https://www.harri.com/swig/", "swig"),
        (_URL, "swig"),
    ],
)
def test_every_harri_portal_reduces_to_its_profile_call(url, slug):
    (board,) = harri_board_of(url)
    assert board.listings_url == f"https://gateway.harri.com/core/api/v1/profile/slug/{slug}"
    assert board.slug == slug


@pytest.mark.parametrize(
    "url",
    [
        # A posting is filed under its store, not the portal listing it.
        "https://harri.com/Swig-Hurricane-BO6X8btvNsBz/job/2612409-shift-lead",
        "https://harri.com/",
        "https://cdn.harri.com/5f8004df/generated/scripts/harri.js",
        "https://gateway.harri.com/core/api/v1/harri_search/search_jobs",
    ],
)
def test_a_harri_page_naming_no_portal_names_no_board(url):
    assert harri_board_of(url) == ()
