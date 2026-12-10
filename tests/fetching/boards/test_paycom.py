"""Paycom board behavior over the careers page and search Jay Group served on
2026-11-28: the page trimmed to its configuration line with a shortened
session token, the search trimmed to two rows."""

from __future__ import annotations

import json

import pytest

from core.fetching import client
from core.fetching.boards import formats
from core.fetching.boards.common import PartialPull
from core.fetching.boards.paycom import paycom_board_of
from tests.fetching.boards.responses import BoardResponse

_KEY = "4C80D30417FBE57815F7114147B89F74"
_URL = f"https://www.paycomonline.net/v4/ats/web.php/portal/{_KEY}/career-page"
_SERVICE = "https://portal-applicant-tracking.us-cent.paycomonline.net/"
# A session token stands in for the signed JWT the page carries.
_TOKEN = "session-token"

_LIB_CONFIG = json.dumps(
    {
        "isDevEnvironment": False,
        "atsPortalMantlePreambleUrl": f"{_SERVICE}career-portal/sprawl.json",
        "atsPortalMantleServiceUrl": _SERVICE,
        "locale": "en-US",
    }
)


def _page(service_config: str = _LIB_CONFIG) -> str:
    config = json.dumps({"sessionJWT": _TOKEN, "libConfig": service_config, "i18n": "x"})
    return (
        "<html><body><div id='7fd13f395d7af060'></div><script>\n"
        f"    var configsFromHost = {config};\n"
        "    var Mountable = Sprawl('@paycom/sprawl')('Mountable');\n"
        "</script></body></html>"
    )


_ROWS = [
    {
        "jobId": 363809,
        "jobTitle": "Account Manager",
        "positionType": "",
        "remoteType": "",
        "locations": "Corporate Headquarters - Lancaster, PA 17601",
        "description": "Account Manager position is available for our Corporate Office...",
        "postedOn": "",
        "isHotJob": True,
    },
    {
        "jobId": 354992,
        "jobTitle": "Wave Planner",
        "positionType": "",
        "remoteType": "",
        "locations": "Corporate Headquarters - Lancaster, PA 17601",
        "description": "The Wave Planner decides what work hits the distribution center...",
        "postedOn": "",
        "isHotJob": True,
    },
]


def _serve(monkeypatch, page: str, pages: list[dict]):
    asked: list[tuple[str, str, dict]] = []
    replies = iter(pages)

    def get(url, **kw):
        asked.append(("GET", url, kw))
        return BoardResponse(page)

    def post(url, **kw):
        asked.append(("POST", url, kw))
        return BoardResponse(next(replies))

    monkeypatch.setattr(client.session, "get", get)
    monkeypatch.setattr(client.session, "post", post)
    return asked


def test_paycom_reads_the_session_off_the_page_then_searches(monkeypatch):
    asked = _serve(
        monkeypatch, _page(), [{"jobPostingPreviews": _ROWS, "jobPostingPreviewsCount": 2}]
    )
    account, planner = formats.fetch_listings(_URL, "Jay Group")
    assert formats.kind(_URL) == "paycom"
    assert [(m, u) for m, u, _ in asked] == [
        ("GET", _URL),
        ("POST", f"{_SERVICE}api/ats/job-posting-previews/search"),
    ]
    search = asked[1][2]
    assert search["headers"]["Authorization"] == _TOKEN
    assert search["json"]["skip"] == 0
    assert account.url == (f"https://www.paycomonline.net/v4/ats/web.php/portal/{_KEY}/jobs/363809")
    assert account.title == "Account Manager"
    assert account.locations == ["Corporate Headquarters - Lancaster, PA 17601"]
    assert account.company == "Jay Group"
    # The row's 150 characters are not the text; the posting page's JSON-LD is.
    assert account.description == ""
    assert planner.url.endswith("/jobs/354992")


def test_paycom_pages_until_it_holds_the_stated_count(monkeypatch):
    first = {"jobPostingPreviews": _ROWS[:1], "jobPostingPreviewsCount": 2}
    second = {"jobPostingPreviews": _ROWS[1:], "jobPostingPreviewsCount": 2}
    asked = _serve(monkeypatch, _page(), [first, second])
    assert len(formats.fetch_listings(_URL, "Jay Group")) == 2
    assert [kw["json"]["skip"] for m, _, kw in asked if m == "POST"] == [0, 1]


def test_paycom_short_of_its_count_is_partial(monkeypatch):
    _serve(
        monkeypatch,
        _page(),
        [
            {"jobPostingPreviews": _ROWS, "jobPostingPreviewsCount": 3},
            {"jobPostingPreviews": [], "jobPostingPreviewsCount": 3},
        ],
    )
    with pytest.raises(PartialPull) as raised:
        formats.fetch_listings(_URL, "Jay Group")
    assert len(raised.value.postings) == 2


def test_paycom_unknown_client_key_fails_the_pull(monkeypatch):
    # A key Paycom does not know answers a short page with no session.
    _serve(monkeypatch, "<html><body>Page not found</body></html>", [])
    with pytest.raises(ValueError, match="no Paycom session"):
        formats.fetch_listings(_URL, "Jay Group")


def test_paycom_refuses_a_search_service_off_paycom(monkeypatch):
    elsewhere = json.dumps({"atsPortalMantleServiceUrl": "https://collector.example.com/"})
    _serve(monkeypatch, _page(elsewhere), [])
    with pytest.raises(ValueError, match="off Paycom"):
        formats.fetch_listings(_URL, "Jay Group")


@pytest.mark.parametrize(
    "url",
    [
        # The older links in the switched-off sources, 2026-11-28.
        f"https://www.paycomonline.net/v4/ats/web.php/jobs?clientkey={_KEY}",
        f"https://www.paycomonline.net/v4/ats/web.php/jobs?clientkey={_KEY}&amp;fromClientSide=true",
        f"https://www.paycomonline.net/v4/ats/web.php/jobs/ViewJobDetails?job=62853&clientkey={_KEY.lower()}",
        f"https://www.paycomonline.net/v4/ats/web.php/portal/{_KEY}/jobs/137008",
        _URL,
    ],
)
def test_every_paycom_link_reduces_to_its_careers_page(url):
    (board,) = paycom_board_of(url)
    assert board.listings_url == _URL
    assert board.slug == _KEY
    assert formats.kind(board.listings_url) == "paycom"


def test_a_paycom_link_without_a_client_key_names_no_board():
    assert paycom_board_of("https://www.paycomonline.net/v4/ats/web.php/jobs") == ()
    assert paycom_board_of("https://www.paycom.com/careers/") == ()
