"""Manatal board behavior over pages of its open career-page API served on
2026-12-14: Syfe's and Torq Interface's jobs, text shortened."""

from __future__ import annotations

import pytest
import requests

from core.fetching import client
from core.fetching.boards import formats
from core.fetching.boards.common import BoardNotFound, PartialPull
from tests.fetching.boards.responses import BoardResponse

_URL = "https://core.api.manatal.com/open/v3/career-page/syfe/jobs/"
_PAGE_2 = f"{_URL}?page=2&page_size=100"


def _job(n: int, **fields) -> dict:
    return {
        "id": 4605390 + n,
        "hash": f"4R77RR5{n}",
        "position_name": f"AI Engineer {n}",
        "description": "<p><strong>Syfe is APAC's largest digital wealth platform</strong>.</p>",
        "country": "India",
        "state": "Haryana",
        "city": "Gurugram",
        "address": "",
        "zipcode": "",
        "location_display": "Gurugram, Haryana, India",
        "is_salary_visible": False,
        "is_remote": False,
        "contract_details": "full_time",
        "is_pinned_in_career_page": False,
        **fields,
    }


def _page(count: int, jobs: list[dict], next_page: str | None = None) -> dict:
    return {"count": count, "next": next_page, "previous": None, "results": jobs}


def _serve(monkeypatch, pages: dict[str, dict]):
    asked: list[tuple[str, dict | None]] = []

    def get(url, params=None, **kw):
        asked.append((url, params))
        return BoardResponse(pages[url])

    monkeypatch.setattr(client.session, "get", get)
    return asked


def test_manatal_follows_next_to_the_last_page(monkeypatch):
    asked = _serve(
        monkeypatch,
        {_URL: _page(3, [_job(1), _job(2)], _PAGE_2), _PAGE_2: _page(3, [_job(3)])},
    )
    out = formats.fetch_listings(_URL, "Syfe")
    assert [p.title for p in out] == ["AI Engineer 1", "AI Engineer 2", "AI Engineer 3"]
    assert formats.kind(_URL) == "manatal"
    # The first page asks for 100 a page; `next` carries its own query.
    assert asked == [(_URL, {"page_size": 100}), (_PAGE_2, None)]


def test_a_manatal_job_is_its_classic_page_place_and_text(monkeypatch):
    _serve(monkeypatch, {_URL: _page(1, [_job(1)])})
    (p,) = formats.fetch_listings(_URL, "Syfe")
    assert p.url == "https://www.careers-page.com/syfe/job/4R77RR51"
    assert p.locations == ["Gurugram, Haryana, India"]
    # The API carries no date.
    assert p.date_posted == 0
    assert p.description == (
        "AI Engineer 1\n\nGurugram, Haryana, India\n\nSyfe is APAC's largest digital wealth "
        "platform\n."
    )
    assert p.raw is not None
    assert "description" not in p.raw
    assert p.raw["hash"] == "4R77RR51"


def test_a_remote_manatal_job_is_also_remote(monkeypatch):
    remote = _job(1, location_display="Boston, Massachusetts, United States", is_remote=True)
    _serve(monkeypatch, {_URL: _page(1, [remote])})
    (p,) = formats.fetch_listings(_URL, "Torq Interface")
    assert p.locations == ["Boston, Massachusetts, United States", "Remote"]


def test_manatal_short_of_its_count_is_partial(monkeypatch):
    _serve(monkeypatch, {_URL: _page(3, [_job(1), _job(2)])})
    with pytest.raises(PartialPull) as caught:
        formats.fetch_listings(_URL, "Syfe")
    assert [p.title for p in caught.value.postings] == ["AI Engineer 1", "AI Engineer 2"]


def test_a_manatal_board_with_no_openings_is_empty(monkeypatch):
    _serve(monkeypatch, {_URL: _page(0, [])})
    assert formats.fetch_listings(_URL, "Syfe") == []


def test_a_slug_manatal_does_not_have_is_not_found(monkeypatch):
    def missing(url, **kw):
        resp = requests.Response()
        resp.status_code, resp.url = 404, url
        resp._content = b'{"detail":"No ClientPortalSettings matches the given query."}'
        return resp

    monkeypatch.setattr(client.session, "get", missing)
    with pytest.raises(BoardNotFound):
        formats.fetch_listings(_URL, "Syfe")


@pytest.mark.parametrize(
    "url",
    [
        "https://syfe.careers-page.com/",
        "https://www.careers-page.com/syfe/job/4R77RR57",
        "https://core.api.manatal.com/open/v3/career-page/syfe/jobs/4605390/",
    ],
)
def test_a_manatal_page_is_not_the_jobs_call(url):
    assert formats.kind(url) == "sheet_era"
