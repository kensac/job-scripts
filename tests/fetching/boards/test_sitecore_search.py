"""Sitecore Search board behavior over replies shaped like ASML's on
2026-12-13: its token endpoint's answer (token replaced), and Discover items
copied from its job search widget, trimmed to the fields read."""

from __future__ import annotations

import pytest

from core.fetching import client
from core.fetching.boards import formats, sitecore_search
from core.fetching.boards.common import PartialPull
from tests.fetching.boards.responses import BoardResponse

_TOKEN = "site-token"
_TOKEN_URL = "https://www.asml.com/api/search-token"
_SEARCH = "https://discover-euc1.sitecorecloud.io/discover/v2/126200477"
_ASML = f"{_SEARCH}?widget=asml_job_search&token={_TOKEN_URL}&language=en&country=us"
_WIDGET = "asml_job_search"
_BODY = (
    "<h2><b>Requirements</b></h2><p>Pre-vocational secondary / secondary vocational "
    "education work and thinking. Experienced.</p><p></p><h2><b>Inclusion and diversity"
    "</b></h2><p>ASML is an Equal Opportunity Employer.</p>"
)


def _item(n: int, **fields):
    return {
        "description": _BODY,
        "id": f"J-0035788{n}",
        "job_date_posted": "2026-11-25T00:00:00",
        "job_location": "Kaosiung, Taiwan",
        "job_type": "Fix",
        "name": f"Field Technician {n}",
        "type": "job_detail_page",
        "url": f"https://www.asml.com/en/careers/find-your-job/field-technician-j0035788{n}",
        **fields,
    }


def _answer(total: int, items: list[dict], **widget):
    return {
        "widgets": [
            {"rfk_id": _WIDGET, "entity": "content", "total_item": total, "content": items} | widget
        ]
    }


def _serve(monkeypatch, search, token: str | None = _TOKEN):
    """The token endpoint hands out `token`; the search is `search(body)`.
    Every request is recorded."""
    asked: list[dict] = []

    def post(url, json=None, headers=None, **kw):
        asked.append({"url": url, "json": json, "headers": headers})
        if url == _TOKEN_URL:
            return BoardResponse({"accessToken": token})
        return BoardResponse(search(json))

    monkeypatch.setattr(client.session, "post", post)
    return asked


def test_sitecore_search_pages_the_widget_with_the_sites_token(monkeypatch):
    monkeypatch.setattr(sitecore_search, "_SITECORE_ROWS", 2)

    def search(body):
        offset = body["widget"]["items"][0]["search"]["offset"]
        return _answer(3, [_item(n) for n in {0: (1, 2), 2: (3,)}[offset]])

    asked = _serve(monkeypatch, search)
    out = formats.fetch_listings(_ASML, "ASML")
    assert [p.title for p in out] == [
        "Field Technician 1",
        "Field Technician 2",
        "Field Technician 3",
    ]
    assert {p.company for p in out} == {"ASML"}
    assert asked[0] == {"url": _TOKEN_URL, "json": {"force": False}, "headers": None}
    searches = asked[1:]
    assert [a["url"] for a in searches] == [_SEARCH, _SEARCH]
    assert {a["headers"]["Authorization"] for a in searches} == {f"Bearer {_TOKEN}"}
    first = searches[0]["json"]
    assert first["context"] == {"locale": {"language": "en", "country": "us"}}
    (widget,) = first["widget"]["items"]
    assert widget["rfk_id"] == _WIDGET
    assert [a["json"]["widget"]["items"][0]["search"]["offset"] for a in searches] == [0, 2]
    assert widget["search"]["limit"] == 2


def test_a_sitecore_item_is_its_url_place_date_and_whole_body(monkeypatch):
    _serve(monkeypatch, lambda body: _answer(1, [_item(1)]))
    (posting,) = formats.fetch_listings(_ASML, "ASML")
    assert posting.url == "https://www.asml.com/en/careers/find-your-job/field-technician-j00357881"
    assert posting.locations == ["Kaosiung, Taiwan"]
    # The day ASML writes without a zone, read in UTC: 2026-11-25.
    assert posting.date_posted == 1795564800
    assert posting.description.startswith(
        "Field Technician 1\n\nKaosiung, Taiwan\n\nRequirements\nPre-vocational"
    )
    assert "Equal Opportunity Employer" in posting.description
    assert "<" not in posting.description
    assert "description" not in (posting.raw or {})


def test_sitecore_search_short_of_its_count_is_partial(monkeypatch):
    def search(body):
        offset = body["widget"]["items"][0]["search"]["offset"]
        return _answer(3, [_item(1), _item(2)] if offset == 0 else [])

    _serve(monkeypatch, search)
    with pytest.raises(PartialPull) as caught:
        formats.fetch_listings(_ASML, "ASML")
    assert [p.title for p in caught.value.postings] == ["Field Technician 1", "Field Technician 2"]


def test_an_empty_sitecore_widget_is_an_empty_pull(monkeypatch):
    asked = _serve(monkeypatch, lambda body: _answer(0, []))
    assert formats.fetch_listings(_ASML, "ASML") == []
    assert len(asked) == 2


def test_a_widget_that_answers_errors_fails_the_pull(monkeypatch):
    errors = [{"message": "page not found for uri", "type": "uri_not_found"}]
    _serve(monkeypatch, lambda body: _answer(0, [], errors=errors))
    with pytest.raises(ValueError, match="uri_not_found"):
        formats.fetch_listings(_ASML, "ASML")


def test_a_reply_without_the_widget_fails_the_pull(monkeypatch):
    _serve(monkeypatch, lambda body: {"dt": 0, "ts": 1797215790545})
    with pytest.raises(ValueError, match="no widget"):
        formats.fetch_listings(_ASML, "ASML")


def test_a_site_that_hands_out_no_token_fails_the_pull(monkeypatch):
    _serve(monkeypatch, lambda body: pytest.fail("searched without a token"), token=None)
    with pytest.raises(ValueError, match="no token"):
        formats.fetch_listings(_ASML, "ASML")


@pytest.mark.parametrize(
    ("query", "missing"),
    [
        ("token=https://www.asml.com/api/search-token&language=en&country=us", "widget"),
        ("widget=asml_job_search&language=en&country=us", "token"),
        ("widget=asml_job_search&token=https://www.asml.com/api/search-token", "language"),
    ],
)
def test_a_listings_url_must_name_widget_token_and_locale(monkeypatch, query, missing):
    _serve(monkeypatch, lambda body: pytest.fail("searched an unnamed widget"))
    with pytest.raises(ValueError, match=f"no Sitecore Search {missing}"):
        formats.fetch_listings(f"{_SEARCH}?{query}", "ASML")


def test_a_token_endpoint_must_be_https(monkeypatch):
    _serve(monkeypatch, lambda body: pytest.fail("asked a plain-http endpoint"))
    url = _ASML.replace("token=https://", "token=http://")
    with pytest.raises(ValueError, match="not an https URL"):
        formats.fetch_listings(url, "ASML")
