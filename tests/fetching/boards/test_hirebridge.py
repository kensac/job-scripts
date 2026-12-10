"""Hirebridge board behavior over the list call Confirm's (cid 8484) and The
Building People's (cid 8099) career centers made on 2026-11-28, trimmed to the
keys read and shortened text."""

from __future__ import annotations

import json

import pytest

from core.fetching import client
from core.fetching.boards import formats
from core.fetching.boards.hirebridge import hirebridge_board_of
from tests.fetching.boards.responses import BoardResponse

_URL = "https://hbapi.hirebridge.com/careercenter/v2/GetJobListings?cid=8099"
_LIST = "https://hbapi.hirebridge.com/careercenter/v2/GetJobListings"


def _row(job_id: str, title: str, place_id: str, place: str, places: str) -> dict:
    return {
        "companyid": "8099",
        "companyname": "The Building People",
        "joblistid": job_id,
        "jobtitle": title,
        "jobloc": place_id,
        "joblocname": place,
        "locations": places,
        "jobintro": "<p>The Building People is a Service-Disabled Veteran-Owned firm.</p>",
        "description": "<p><strong>Responsibilities</strong></p><ul><li>Maintain controls</li></ul>",
        "descriptioninternal": "",
        "skills": "<p>Five years of building automation experience.</p>",
        "extrainfo": "<p>Salary is commensurate with experience.</p>",
        "benefits": "",
        "url": (
            "https://recruit.hirebridge.com/v3/careercenter/v2/details.aspx"
            f"?jid={job_id}&cid=8099&locvalue={place_id}"
        ),
        "publicdate": "9/11/2025",
        "joblist": {"joblistid": job_id, "skilldesc": "<p>Five years...</p>"},
    }


# One posting open in two places is two rows, each naming both places.
_ROWS = [
    _row("913767", "Facility Manager", "1029", "Alexandria, VA", "Alexandria, VA; Arlington, VA"),
    _row("913767", "Facility Manager", "1031", "Arlington, VA", "Alexandria, VA; Arlington, VA"),
    _row("897112", "Building Controls Technician", "1028", "Albuquerque, NM", "Albuquerque, NM"),
]


def _serve(monkeypatch, *batches: list[dict]):
    asked: list[tuple[str, dict]] = []
    replies = iter(batches)

    def get(url, **kw):
        asked.append((url, kw))
        # The reply is a JSON string whose content is the JSON list.
        return BoardResponse(json.dumps(next(replies)))

    monkeypatch.setattr(client.session, "get", get)
    return asked


def test_hirebridge_folds_a_postings_rows_into_one(monkeypatch):
    asked = _serve(monkeypatch, _ROWS)
    manager, technician = formats.fetch_listings(_URL, "The Building People")
    assert formats.kind(_URL) == "hirebridge"
    assert [url for url, _ in asked] == [_LIST]
    assert asked[0][1]["params"] == {
        "cid": "8099",
        "language": "en",
        "startrow": "1",
        "endrow": "5000",
    }
    assert manager.url == (
        "https://recruit.hirebridge.com/v3/careercenter/v2/details.aspx?jid=913767&cid=8099"
    )
    assert manager.locations == ["Alexandria, VA", "Arlington, VA"]
    assert "Maintain controls" in manager.description
    assert "Five years of building automation" in manager.description
    # The employer's boilerplate is the same on every posting and is not its text.
    assert "Veteran-Owned" not in manager.description
    assert manager.raw is not None and "joblist" not in manager.raw
    assert technician.date_posted == 1757548800


def test_hirebridge_asks_again_only_after_a_full_batch(monkeypatch):
    full = [_row(str(i), f"Job {i}", "1", "Remote", "Remote") for i in range(5000)]
    asked = _serve(monkeypatch, full, _ROWS[2:])
    assert len(formats.fetch_listings(_URL, "The Building People")) == 5001
    assert [kw["params"]["startrow"] for _, kw in asked] == ["1", "5001"]


def test_hirebridge_empty_board_is_empty(monkeypatch):
    _serve(monkeypatch, [])
    assert formats.fetch_listings(_URL, "The Building People") == []


@pytest.mark.parametrize(
    "url",
    [
        # The links the switched-off sources carried, 2026-11-28.
        "https://recruit.hirebridge.com/v3/CareerCenter/v2?cid=8099",
        "https://recruit.hirebridge.com/v3/FastApply/?cid=8099&jid=537708",
        "https://recruit.hirebridge.com/v3/careercenter/v2/details.aspx?jid=913767&CID=8099",
        _URL,
    ],
)
def test_every_hirebridge_page_reduces_to_its_list_call(url):
    (board,) = hirebridge_board_of(url)
    assert board.listings_url == _URL
    assert board.slug == "8099"


def test_a_hirebridge_page_without_a_client_names_no_board():
    assert hirebridge_board_of("https://recruit.hirebridge.com/v3/CareerCenter/v2") == ()
    assert hirebridge_board_of("https://www.hirebridge.com/?cid=8099") == ()
