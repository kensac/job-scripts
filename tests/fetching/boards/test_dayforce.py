"""Dayforce board behavior over the search Corpay's careers site served on
2026-11-28, trimmed to one row with a shortened description."""

from __future__ import annotations

import pytest

from core.fetching import client
from core.fetching.boards import formats
from core.fetching.boards.common import PartialPull
from core.fetching.boards.dayforce import dayforce_board_of
from tests.fetching.boards.responses import BoardResponse

_URL = "https://jobs.dayforcehcm.com/en-US/corpay/CANDIDATEPORTAL"
_SEARCH = "https://jobs.dayforcehcm.com/api/geo/corpay/jobposting/search"


def _row(posting_id: int, title: str, *, remote: bool = False) -> dict:
    return {
        "clientNamespace": "corpay",
        "jobBoardId": 1,
        "jobPostingId": posting_id,
        "jobReqId": 14793,
        "jobTitle": title,
        "jobDescription": (
            "What We Need\nCorpay is currently looking to hire a Production Support "
            "Engineer within our Corpay Payables division.&nbsp;This position is in Beaverton."
        ),
        "hasVirtualLocation": remote,
        "postingStartTimestampUTC": "2026-11-27T05:00:00+00:00",
        "postingExpiryTimestampUTC": None,
        "isEvergreen": False,
        "postingLocations": [
            {
                "formattedAddress": "Beaverton, OR, USA",
                "locationId": 83,
                "locationType": 2,
                "isoCountryCode": "US",
                "stateCode": "OR",
                "cityName": "Beaverton",
            }
        ],
        "postingAppliedStatus": {"jobPostingId": posting_id, "hasApplied": False},
        "searchScore": 0,
    }


def _serve(monkeypatch, pages: list[dict]):
    asked: list[tuple[str, str, dict]] = []
    replies = iter(pages)

    def get(url, **kw):
        asked.append(("GET", url, kw))
        return BoardResponse({"csrfToken": "bf0b7e2adb36"})

    def post(url, **kw):
        asked.append(("POST", url, kw))
        return BoardResponse(next(replies))

    monkeypatch.setattr(client.session, "get", get)
    monkeypatch.setattr(client.session, "post", post)
    return asked


def _page(rows: list[dict], stated: int, offset: int = 0) -> dict:
    return {"jobPostings": rows, "maxCount": stated, "offset": offset, "count": len(rows)}


def test_dayforce_searches_with_the_sites_csrf_token(monkeypatch):
    asked = _serve(monkeypatch, [_page([_row(57780, "Production Support Engineer")], 1)])
    (posting,) = formats.fetch_listings(_URL, "Corpay")
    assert formats.kind(_URL) == "dayforce"
    assert [(m, u) for m, u, _ in asked] == [
        ("GET", "https://jobs.dayforcehcm.com/api/auth/csrf"),
        ("POST", _SEARCH),
    ]
    search = asked[1][2]
    assert search["headers"] == {"X-CSRF-TOKEN": "bf0b7e2adb36"}
    assert search["json"]["jobBoardCode"] == "CANDIDATEPORTAL"
    assert search["json"]["cultureCode"] == "en-US"
    assert posting.url == f"{_URL}/jobs/57780"
    assert posting.title == "Production Support Engineer"
    assert posting.locations == ["Beaverton, OR, USA"]
    assert posting.date_posted == 1795755600
    # Every row carries the whole text.
    assert "Corpay Payables division" in posting.description


def test_dayforce_pages_by_its_start_until_the_stated_count(monkeypatch):
    first = _page([_row(1, "A"), _row(2, "B", remote=True)], 3)
    second = _page([_row(3, "C")], 3, offset=2)
    asked = _serve(monkeypatch, [first, second])
    _, b, c = formats.fetch_listings(_URL, "Corpay")
    assert [kw["json"]["paginationStart"] for m, _, kw in asked if m == "POST"] == [0, 2]
    assert b.locations == ["Beaverton, OR, USA", "Remote"]
    assert c.url.endswith("/jobs/3")


def test_dayforce_board_at_the_search_window_is_partial(monkeypatch):
    # Parking Management's board stated 500 and its page at 500 was empty:
    # the window, not the board (2026-11-28).
    _serve(monkeypatch, [_page([_row(1, "A")], 500), _page([], 500, offset=1)])
    with pytest.raises(PartialPull) as raised:
        formats.fetch_listings(_URL, "Parking Management")
    assert len(raised.value.postings) == 1


def test_dayforce_unknown_client_fails_the_pull(monkeypatch):
    class Missing(BoardResponse):
        status_code = 404

        def raise_for_status(self):
            raise ValueError("404 Not Found")

    _serve(monkeypatch, [])
    monkeypatch.setattr(client.session, "post", lambda url, **kw: Missing({"status": 404}))
    with pytest.raises(ValueError, match="404"):
        formats.fetch_listings(_URL, "Corpay")


@pytest.mark.parametrize(
    "url, listings_url",
    [
        (_URL, _URL),
        (f"{_URL}/jobs/57780", _URL),
        # Where the older CandidatePortal links redirect, without a culture.
        (
            "https://jobs.dayforcehcm.com/hightower/CANDIDATEPORTAL",
            "https://jobs.dayforcehcm.com/en-US/hightower/CANDIDATEPORTAL",
        ),
        (
            "https://jobs.dayforcehcm.com/fr-CA/lexitas/Lexitas",
            "https://jobs.dayforcehcm.com/fr-CA/lexitas/Lexitas",
        ),
    ],
)
def test_dayforce_pages_reduce_to_their_careers_site(url, listings_url):
    (board,) = dayforce_board_of(url)
    assert board.listings_url == listings_url
    assert formats.kind(listings_url) == "dayforce"


def test_dayforce_links_that_name_no_site_name_no_board():
    # The older links name no career site code; only their redirect does.
    assert dayforce_board_of("https://usr58.dayforcehcm.com/CandidatePortal/en-US/hightower") == ()
    assert dayforce_board_of("https://jobs.dayforcehcm.com/en-US/corpay") == ()
    assert dayforce_board_of("https://jobs.dayforcehcm.com/api/auth/csrf") == ()
