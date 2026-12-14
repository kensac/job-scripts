"""Coveo board behavior over replies shaped like SLB's on 2026-12-13: the
careers page trimmed to its Coveo inputs (key replaced), and search results
copied from its index, trimmed to the fields read."""

from __future__ import annotations

import pytest

from core.fetching import client
from core.fetching.boards import coveo, formats
from core.fetching.boards.common import PartialPull
from tests.fetching.boards.responses import BoardResponse

_PAGE_URL = "https://careers.slb.com/job-listing"
_ORG = "schlumbergerproduction0cs2zrh7"
_KEY = "xx-public-search-key"
_SEARCH = f"https://{_ORG}.org.coveo.com/rest/search/v2"
_PAGE = f"""<html><body>
<input type="hidden" name="topic" id="hdn-topic" value="" />
<input type="hidden" id="organizationId" value="{_ORG}" />
<input type="hidden" id="accessToken" value="{_KEY}" />
<input type="hidden" id="searchHub" value="CoveoJobsHub" />
<input type="hidden" id="searchsource" value="ATS_Jobs_Source - Prod" />
<atomic-search-interface></atomic-search-interface>
</body></html>"""
_MACHINIST = (
    '<![CDATA[ <p><strong>Job Summary</strong></p><ul type="disc"><li>Executing the '
    "machining operation as per routing</li></ul><p><strong>Education:</strong></p>"
    '<ul type="disc"><li>Diploma/Trade Certificate in Metal or Precision Engineering</li>'
    "</ul> ]]>"
)


def _result(n: int, **raw):
    uri = f"https://careers.slb.com/jobdescription.aspx?id=EF1838{n}-en_US 1"
    fields = {
        "title": f"Machinist {n}",
        "city": "Tanjung Pelepas",
        "country": ["Malaysia"],
        "jobposteddate": 1788364800000,
        "description": _MACHINIST,
        "source": "ATS_Jobs_Source - Prod",
    }
    return {"title": f"Machinist {n}", "clickUri": uri, "raw": {**fields, **raw}}


def _serve(monkeypatch, search, page: str = _PAGE):
    """The careers page is `page`; the search is `search(body)`. Every
    search request is recorded."""
    asked: list[dict] = []

    def get(url, **kw):
        assert url == _PAGE_URL
        return BoardResponse(page)

    def post(url, params=None, json=None, headers=None, **kw):
        asked.append({"url": url, "params": params, "json": json, "headers": headers})
        return BoardResponse(search(json))

    monkeypatch.setattr(client.session, "get", get)
    monkeypatch.setattr(client.session, "post", post)
    return asked


def test_coveo_pages_the_search_the_careers_page_configures(monkeypatch):
    monkeypatch.setattr(coveo, "_COVEO_ROWS", 2)

    def search(body):
        rows = {0: (1, 2), 2: (3,)}[body["firstResult"]]
        return {"totalCount": 3, "results": [_result(n) for n in rows]}

    asked = _serve(monkeypatch, search)
    out = formats.fetch_listings(_PAGE_URL, "SLB")
    assert [p.title for p in out] == ["Machinist 1", "Machinist 2", "Machinist 3"]
    assert {p.company for p in out} == {"SLB"}
    assert [(a["url"], a["json"]["firstResult"]) for a in asked] == [(_SEARCH, 0), (_SEARCH, 2)]
    first = asked[0]
    assert first["params"] == {"organizationId": _ORG}
    assert first["headers"] == {"Authorization": f"Bearer {_KEY}"}
    assert first["json"]["searchHub"] == "CoveoJobsHub"
    assert first["json"]["cq"] == '@source=="ATS_Jobs_Source - Prod"'
    assert first["json"]["numberOfResults"] == 2


def test_a_coveo_result_is_its_page_place_date_and_whole_body(monkeypatch):
    _serve(monkeypatch, lambda body: {"totalCount": 1, "results": [_result(1)]})
    (posting,) = formats.fetch_listings(_PAGE_URL, "SLB")
    assert posting.url == "https://careers.slb.com/jobdescription.aspx?id=EF18381-en_US+1"
    assert posting.locations == ["Tanjung Pelepas, Malaysia"]
    assert posting.date_posted == 1788364800
    # The CDATA wrapper is unwrapped, so the body is text and not markup.
    assert posting.description.startswith("Machinist 1\n\nTanjung Pelepas, Malaysia\n\nJob Summary")
    assert "Diploma/Trade Certificate" in posting.description
    assert "<" not in posting.description
    assert "description" not in (posting.raw or {})


def test_a_coveo_result_without_a_body_stores_no_text(monkeypatch):
    # SLB's early-careers program pages, one per country, carry no body or
    # date, and one of them no city.
    row = _result(1, city=None, country=["Nigeria"])
    del row["raw"]["description"], row["raw"]["jobposteddate"]
    _serve(monkeypatch, lambda body: {"totalCount": 1, "results": [row]})
    (posting,) = formats.fetch_listings(_PAGE_URL, "SLB")
    assert posting.description == ""
    assert posting.date_posted == 0
    assert posting.locations == ["Nigeria"]


def test_coveo_short_of_its_count_is_partial(monkeypatch):
    _serve(
        monkeypatch,
        lambda body: (
            {"totalCount": 3, "results": [_result(1), _result(2)]}
            if body["firstResult"] == 0
            else {"totalCount": 3, "results": []}
        ),
    )
    with pytest.raises(PartialPull) as caught:
        formats.fetch_listings(_PAGE_URL, "SLB")
    assert [p.title for p in caught.value.postings] == ["Machinist 1", "Machinist 2"]


def test_an_empty_coveo_board_is_an_empty_pull(monkeypatch):
    asked = _serve(monkeypatch, lambda body: {"totalCount": 0, "results": []})
    assert formats.fetch_listings(_PAGE_URL, "SLB") == []
    assert len(asked) == 1


def test_a_page_without_its_coveo_configuration_fails_the_pull(monkeypatch):
    page = _PAGE.replace('id="searchsource" value="ATS_Jobs_Source - Prod"', 'id="other"')
    _serve(monkeypatch, lambda body: pytest.fail("searched without a configuration"), page)
    with pytest.raises(ValueError, match="no Coveo searchsource"):
        formats.fetch_listings(_PAGE_URL, "SLB")


def test_a_refused_coveo_search_fails_the_pull(monkeypatch):
    def get(url, **kw):
        return BoardResponse(_PAGE)

    monkeypatch.setattr(client.session, "get", get)
    monkeypatch.setattr(
        client.session, "post", lambda url, **kw: BoardResponse({"message": "no"}, status=401)
    )
    with pytest.raises(Exception, match="401"):
        formats.fetch_listings(_PAGE_URL, "SLB")
