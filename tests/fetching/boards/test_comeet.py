"""Comeet board behavior over IRONSCALES' hosted careers page (company uid
1A.007) served on 2026-11-28, trimmed to the script assignments around its
positions, two positions, the keys read and shortened text."""

from __future__ import annotations

import json

import pytest

from core.fetching import boards
from core.fetching.boards.comeet import comeet_board_of, read_comeet
from tests.fetching.boards.responses import BoardResponse

_URL = "https://www.comeet.com/jobs/ironscales/1A.007"


def _position(uid: str, title: str, slug: str, location: dict, **extra) -> dict:
    return {
        "name": title,
        "department": "Success",
        "location": location,
        "url_comeet_hosted_page": f"{_URL}/{slug}/{uid}",
        "url_active_page": f"{_URL}/{slug}/{uid}",
        "employment_type": "Full-time",
        "uid": uid,
        "custom_fields": {
            "details": [
                {
                    "name": "Description",
                    "value": "<h2>About IRONSCALES</h2><p>We fight phishing.</p>",
                },
                {"name": "Requirements", "value": "<ul><li>Five years in SaaS sales</li></ul>"},
            ]
        },
        "time_updated": "2026-11-25T19:30:58Z",
        "company_name": "IRONSCALES",
        "is_internal": False,
        "workplace_type": "On-site",
    } | extra


_POSITIONS = [
    _position(
        "D9.570",
        "Account Manager",
        "account-manager",
        {
            "name": "Atlanta HQ",
            "country": "US",
            "city": "Sandy Springs",
            "state": "GA",
            "is_remote": False,
        },
    ),
    _position(
        "CE.076",
        "AI Platform Engineering Manager",
        "ai-platform-engineering-manager",
        {"name": "Israel", "country": "IL", "city": "Ramat Gan", "state": None, "is_remote": True},
    ),
    _position(
        "11.111",
        "Internal Transfer: Support Lead",
        "internal-transfer-support-lead",
        {"name": "Atlanta HQ", "country": "US", "city": "Sandy Springs", "state": "GA"},
        is_internal=True,
    ),
]


def _page(positions) -> str:
    return (
        "<script>\n"
        '       COMPANY_DATA = {"name": "IRONSCALES", "company_uid": "1A.007", "slug": "ironscales"};\n'
        f"       COMPANY_POSITIONS_DATA = {json.dumps(positions)};\n"
        "       POSITION_DATA = null;\n"
        "</script>"
    )


def _serve(monkeypatch, page: str):
    asked: list[str] = []

    def get(url, **kw):
        asked.append(url)
        return BoardResponse(page)

    monkeypatch.setattr(boards._session, "get", get)
    return asked


def test_comeet_reads_every_public_position_with_its_text(monkeypatch):
    asked = _serve(monkeypatch, _page(_POSITIONS))
    manager, platform = read_comeet(_URL, "IRONSCALES")
    assert asked == [_URL]
    assert manager.url == f"{_URL}/account-manager/D9.570"
    # The office's name is not a place; its city is.
    assert manager.locations == ["Sandy Springs, GA, US"]
    assert "We fight phishing" in manager.description
    assert "Five years in SaaS sales" in manager.description
    assert manager.raw is not None and "custom_fields" not in manager.raw
    assert platform.locations == ["Ramat Gan, IL", "Remote"]
    assert manager.date_posted == 0


def test_comeet_empty_board_is_empty(monkeypatch):
    _serve(monkeypatch, _page([]))
    assert read_comeet(_URL, "IRONSCALES") == []


def test_comeet_page_without_positions_fails(monkeypatch):
    # An unknown company redirects to Comeet's home page, which carries none.
    _serve(monkeypatch, "<html><title>Comeet</title><body>Hire better</body></html>")
    with pytest.raises(ValueError):
        read_comeet(_URL, "IRONSCALES")


@pytest.mark.parametrize(
    "url",
    [
        # The links the switched-off sources' careers pages carried, 2026-11-28.
        _URL,
        f"{_URL}/account-manager/D9.570",
        "https://www.comeet.co/jobs/ironscales/1A.007",
        "https://www.comeet.com/jobs/IRONSCALES/1a.007/",
    ],
)
def test_every_comeet_page_reduces_to_its_hosted_page(url):
    (board,) = comeet_board_of(url)
    assert board == (_URL, "ironscales")


@pytest.mark.parametrize(
    "url",
    [
        "https://www.comeet.com/",
        "https://www.comeet.com/jobs/ironscales",
        "https://www.comeet.com/en/articles/5342603-cookie-policy-for-careers-website",
        "https://www.comeet.co/careers-api/2.0/company/1A.007/positions",
    ],
)
def test_a_comeet_page_naming_no_company_names_no_board(url):
    assert comeet_board_of(url) == ()
