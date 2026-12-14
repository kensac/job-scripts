"""csod board behavior over replies shaped like the live ones on 2026-12-13:
Linde's career site page, trimmed to its context script, and search rows
copied from Linde's site, trimmed to the fields read."""

from __future__ import annotations

import datetime

import pytest

from core.fetching import client
from core.fetching.boards import csod, formats
from core.fetching.boards.common import PartialPull
from tests.fetching.boards.responses import BoardResponse

_LINDE = "https://linde.csod.com/ux/ats/careersite/23/home?c=linde"
_TOKEN = "site-token"
_SEARCH = "https://eu-fra.api.csod.com/rec-job-search/external/jobs"


def _page(token: str | None = _TOKEN, culture: str = '"cultureID":1,"cultureName":"en-US"') -> str:
    """The career site's page as it answered, its context trimmed."""
    token_field = f',"token":"{token}"' if token else ""
    return (
        '<!DOCTYPE html><html><body><div id="cs-root"></div>'
        '<script type="text/javascript">if(!csod.context  || !csod.context.token)  '
        f'csod.context={{"corp":"linde","user":-1712,{culture},"package":"career-site",'
        '"endpoints":{"cloud":"https://eu-fra.api.csod.com/","api":"/"}'
        f'{token_field},"debug":false,"officeUser":null}};</script>'
        '<script type="text/javascript">csod.player.initialize(csod.context);</script>'
        "</body></html>"
    )


def _row(n: int, date: str = "12/11/2026", places=(("Houston", "TX", "US"),)) -> dict:
    return {
        "requisitionId": 35180 + n,
        "postingEffectiveDate": date,
        "postingExpirationDate": "-",
        "displayJobTitle": f"Operations Technician {n}",
        "locations": [{"city": c, "state": s, "country": k} for c, s, k in places],
        "externalDescription": " In this role, you will operate complex process equipment ",
    }


def _serve(monkeypatch, search, page: str | None = None):
    """The career site answers `page`; the search answers `search(body)`.
    Every request is recorded."""
    asked: list[dict] = []

    def get(url, **kw):
        asked.append({"method": "GET", "url": url})
        return BoardResponse(page if page is not None else _page())

    def post(url, json=None, headers=None, **kw):
        asked.append({"method": "POST", "url": url, "json": json, "headers": headers})
        return BoardResponse({"status": "Success", "data": search(json)})

    monkeypatch.setattr(client.session, "get", get)
    monkeypatch.setattr(client.session, "post", post)
    return asked


def test_csod_reads_every_page_with_the_sites_token_on_its_cloud(monkeypatch):
    monkeypatch.setattr(csod, "_CSOD_ROWS", 2)

    def search(body):
        rows = {1: (1, 2), 2: (3,)}[body["pageNumber"]]
        return {"totalCount": 3, "requisitions": [_row(n) for n in rows]}

    asked = _serve(monkeypatch, search)
    out = formats.fetch_listings(_LINDE, "Linde")
    assert [p.title for p in out] == [f"Operations Technician {n}" for n in (1, 2, 3)]
    assert out[0].url == (
        "https://linde.csod.com/ux/ats/careersite/23/home/requisition/35181?c=linde"
    )
    assert out[0].locations == ["Houston, TX, US"]
    assert {p.company for p in out} == {"Linde"}
    assert out[0].description == ""
    assert out[0].date_posted == int(
        datetime.datetime(2026, 12, 11, tzinfo=datetime.UTC).timestamp()
    )
    assert asked[0] == {"method": "GET", "url": _LINDE}
    searches = asked[1:]
    assert [(a["url"], a["json"]["pageNumber"], a["json"]["pageSize"]) for a in searches] == [
        (_SEARCH, 1, 2),
        (_SEARCH, 2, 2),
    ]
    assert {a["headers"]["Authorization"] for a in searches} == {f"Bearer {_TOKEN}"}
    body = searches[0]["json"]
    assert (body["careerSiteId"], body["careerSitePageId"]) == (23, 23)
    assert (body["cultureId"], body["cultureName"]) == (1, "en-US")


def test_csod_names_every_place_and_reads_a_date_only_in_a_known_spelling(monkeypatch):
    rows = [
        _row(1, places=(("Pittsburg", "CA", "US"), ("Magna", "UT", "US"))),
        _row(2, date="2026-12-11"),
        _row(3, date="11.12.2026"),
    ]
    _serve(monkeypatch, lambda body: {"totalCount": 3, "requisitions": rows})
    first, second, third = formats.fetch_listings(_LINDE, "Linde")
    assert first.locations == ["Pittsburg, CA, US", "Magna, UT, US"]
    assert second.date_posted == first.date_posted > 0
    assert third.date_posted == 0


def test_csod_reads_a_month_first_date_only_in_en_us(monkeypatch):
    page = _page(culture='"cultureID":3,"cultureName":"fr-CA"')
    asked = _serve(
        monkeypatch, lambda body: {"totalCount": 1, "requisitions": [_row(1)]}, page=page
    )
    (posting,) = formats.fetch_listings(_LINDE, "Linde")
    assert posting.date_posted == 0
    assert (asked[1]["json"]["cultureId"], asked[1]["json"]["cultureName"]) == (3, "fr-CA")


def test_csod_short_of_its_count_is_partial(monkeypatch):
    _serve(monkeypatch, lambda body: {"totalCount": 3, "requisitions": [_row(1), _row(2)]})
    with pytest.raises(PartialPull) as caught:
        formats.fetch_listings(_LINDE, "Linde")
    assert len(caught.value.postings) == 2


def test_an_empty_csod_board_is_an_empty_pull(monkeypatch):
    _serve(monkeypatch, lambda body: {"totalCount": 0, "requisitions": []})
    assert formats.fetch_listings(_LINDE, "Linde") == []


def test_a_site_page_without_a_token_fails_the_pull(monkeypatch):
    page = "<html><head><title>Error</title></head><body>An error occurred</body></html>"
    _serve(monkeypatch, lambda body: pytest.fail("searched without a token"), page=page)
    with pytest.raises(ValueError, match="no token"):
        formats.fetch_listings(_LINDE, "Linde")


def test_a_search_that_did_not_succeed_fails_the_pull(monkeypatch):
    asked: list[str] = []
    monkeypatch.setattr(client.session, "get", lambda url, **kw: BoardResponse(_page()))

    def post(url, **kw):
        asked.append(url)
        return BoardResponse({"status": "Error", "data": None})

    monkeypatch.setattr(client.session, "post", post)
    with pytest.raises(ValueError, match="Error"):
        formats.fetch_listings(_LINDE, "Linde")
    assert asked == [_SEARCH]
