"""ADP MyJobs board behavior over replies shaped like the live ones on
2026-12-13: the career site's configuration, trimmed to the token, and search
rows copied from ADP's and Sempra's sites, trimmed to the fields read."""

from __future__ import annotations

import pytest

from core.fetching import client
from core.fetching.boards import adp_myjobs, formats
from core.fetching.boards.common import PartialPull
from tests.fetching.boards.responses import BoardResponse

_TOKEN = "site-token"
_ADP = "https://myjobs.adp.com/apply/cx?c=1046545&d=External"
_SEMPRA = "https://myjobs.adp.com/sempra/cx"
_CONFIG = "https://myjobs.adp.com/public/staffing/v1/career-site/"
_SEARCH = (
    "https://my.adp.com/myadp_prefix/mycareer/public/staffing/v1/job-requisitions/"
    "apply-custom-filters"
)


def _place(city, state, country):
    return {
        "itemID": "5000095808506",
        "address": {
            "cityName": city,
            "countrySubdivisionLevel1": {"codeValue": state, "longName": state},
            "country": {"codeValue": country, "longName": country},
        },
    }


def _row(n, places=(("Alpharetta", "GA", "USA"),)):
    return {
        "reqId": f"500124313540{n}",
        "jobTitle": f"Req {n}",
        "publishedJobTitle": f"Role {n}",
        "clientRequisitionID": f"28297{n}",
        "requisitionLocations": [_place(*p) for p in places],
    }


def _serve(monkeypatch, search, token: str | None = _TOKEN):
    """The configuration hands out `token`; the search is `search(params)`.
    Every request is recorded."""
    asked: list[dict] = []

    def get(url, params=None, headers=None, **kw):
        asked.append({"url": url, "params": params, "headers": headers})
        if url.startswith(_CONFIG):
            return BoardResponse({"clientName": "ADP", "myJobsToken": token})
        return BoardResponse(search(params or {}))

    monkeypatch.setattr(client.session, "get", get)
    return asked


def test_adp_myjobs_reads_every_page_with_the_sites_token(monkeypatch):
    monkeypatch.setattr(adp_myjobs, "_MYJOBS_ROWS", 2)

    def search(params):
        rows = {0: (1, 2), 2: (3,)}[params["$skip"]]
        return {"count": 3, "jobRequisitions": [_row(n) for n in rows]}

    asked = _serve(monkeypatch, search)
    out = formats.fetch_listings(_ADP, "ADP")
    assert [p.title for p in out] == ["Role 1", "Role 2", "Role 3"]
    assert out[0].url == (
        "https://myjobs.adp.com/apply/cx/job-details?c=1046545&d=External&reqId=5001243135401"
    )
    assert out[0].locations == ["Alpharetta, GA, USA"]
    assert {p.company for p in out} == {"ADP"}
    # The configuration is asked with the site's employer keys, as the page asks it.
    assert asked[0]["url"] == f"{_CONFIG}apply"
    assert asked[0]["params"] == {"c": "1046545", "d": "External"}
    searches = asked[1:]
    assert [(a["url"], a["params"]["$skip"], a["params"]["$top"]) for a in searches] == [
        (_SEARCH, 0, 2),
        (_SEARCH, 2, 2),
    ]
    assert {a["headers"]["myJobsToken"] for a in searches} == {_TOKEN}


def test_adp_myjobs_names_every_place_and_falls_back_to_the_title(monkeypatch):
    row = _row(1, (("Alpharetta", "GA", "USA"), ("El Paso", "TX", "USA")))
    row["publishedJobTitle"] = ""
    _serve(monkeypatch, lambda params: {"count": 1, "jobRequisitions": [row]})
    (posting,) = formats.fetch_listings(_SEMPRA, "Sempra")
    assert posting.title == "Req 1"
    assert posting.locations == ["Alpharetta, GA, USA", "El Paso, TX, USA"]
    assert posting.url == "https://myjobs.adp.com/sempra/cx/job-details?reqId=5001243135401"


def test_adp_myjobs_short_of_its_count_is_partial(monkeypatch):
    _serve(monkeypatch, lambda params: {"count": 3, "jobRequisitions": [_row(1), _row(2)]})
    with pytest.raises(PartialPull) as caught:
        formats.fetch_listings(_SEMPRA, "Sempra")
    assert [p.title for p in caught.value.postings] == ["Role 1", "Role 2"]


def test_an_empty_adp_myjobs_board_is_an_empty_pull(monkeypatch):
    _serve(monkeypatch, lambda params: {"count": 0})
    assert formats.fetch_listings(_SEMPRA, "Sempra") == []


def test_a_site_that_hands_out_no_token_fails_the_pull(monkeypatch):
    _serve(monkeypatch, lambda params: pytest.fail("searched without a token"), token=None)
    with pytest.raises(ValueError, match="no token"):
        formats.fetch_listings(_SEMPRA, "Sempra")
