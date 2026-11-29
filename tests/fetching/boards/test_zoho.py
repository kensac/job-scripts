"""Zoho Recruit board behavior over the listing call Fusion Growth Partners'
(growwithfusion), RelPro's and HEROIC's career pages made on 2026-11-28,
trimmed to the keys read and shortened text."""

from __future__ import annotations

import pytest

from core.fetching import boards
from core.fetching.boards.zoho import read_zoho, zoho_board_of

_URL = "https://growwithfusion.zohorecruit.com/recruit/v2/public/Job_Openings?pagename=Careers"
_LIST = "https://growwithfusion.zohorecruit.com/recruit/v2/public/Job_Openings"

_OPEN = {
    "Remote_Job": "Yes",
    "Posting_Title": "Virtual Assistant for Website, CRM & Social Media Migration",
    "City": "",
    "Industry": "Real Estate",
    "Job_Description": (
        "Virtual Assistant - Platform Migration Project - Work from Home Making $6/USD per "
        "hour on average. We're looking for English-proficient Virtual Assistants."
    ),
    "Job_Type": "Contract",
    "Job_Opening_Name": "Virtual Assistant for Website, CRM & Social Media Migration",
    "State": "",
    "Country": "",
    "$url": (
        "https://growwithfusion.zohorecruit.com/jobs/Careers/713893000030698109/"
        "Virtual-Assistant-for-Website-CRM-Social-Media-Migration?source=CareerSite"
    ),
    "id": "713893000030698109",
    "Publish": True,
    "Date_Opened": "09/08/2026",
    "Keep_on_Career_Site": False,
}
# A filled position the tenant keeps on its page: the embed marks it
# "Position filled".
_FILLED = {
    "Posting_Title": "Acquisition Associate/Remote Sales",
    "City": "Cairo",
    "Job_Description": "Acquisition Associate: Start Your Career with Fusion Growth Partners.",
    "Job_Opening_Name": "Acquisition Associate/Remote Sales",
    "State": "AI Gharbiyah",
    "Country": "Egypt",
    "$url": (
        "https://growwithfusion.zohorecruit.com/jobs/Careers/713893000004043391/"
        "Acquisition-Associate-Remote-Sales?source=CareerSite"
    ),
    "id": "713893000004043391",
    "Publish": False,
    "Date_Opened": "09/01/2026",
    "Keep_on_Career_Site": True,
}
# RelPro's page shows a teaser: 150 characters and "...".
_TEASER = {
    "Posting_Title": "Software Developer",
    "City": "New York",
    "Job_Description": (
        "RelPro is a B2B Sales Intelligence Platform with coverage of 150 million global "
        "business decision makers across 7 million companies. Our customers use..."
    ),
    "Job_Opening_Name": "Software Developer",
    "State": "New York",
    "Country": "United States",
    "$url": (
        "https://careers.relpro.com/jobs/Careers/464058000000294275/Software-Developer"
        "?source=CareerSite"
    ),
    "id": "464058000000294275",
    "Publish": True,
    "Date_Opened": "11/13/2026",
}


class _Reply:
    def __init__(self, body: dict, status: int = 200):
        self.body = body
        self.status_code = status

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def json(self):
        return self.body


def _serve(monkeypatch, reply: _Reply):
    asked: list[tuple[str, dict]] = []

    def get(url, **kw):
        asked.append((url, kw))
        return reply

    monkeypatch.setattr(boards._session, "get", get)
    return asked


def test_zoho_reads_the_open_postings_of_one_reply(monkeypatch):
    asked = _serve(monkeypatch, _Reply({"code": "success", "data": [_OPEN, _FILLED, _TEASER]}))
    assistant, developer = read_zoho(_URL, "Fusion Growth Partners")
    assert [url for url, _ in asked] == [_LIST]
    assert asked[0][1]["params"]["pagename"] == "Careers"
    assert "Job_Description" in asked[0][1]["params"]["extra_fields"]
    assert assistant.url == (
        "https://growwithfusion.zohorecruit.com/jobs/Careers/713893000030698109/"
        "Virtual-Assistant-for-Website-CRM-Social-Media-Migration"
    )
    assert assistant.locations == ["Remote"]
    assert "English-proficient" in assistant.description
    assert assistant.raw is not None and "Job_Description" not in assistant.raw
    assert assistant.date_posted == 1788825600
    # A posting linked on the tenant's own domain is kept on the tenant host.
    assert developer.url.startswith("https://growwithfusion.zohorecruit.com/jobs/Careers/")
    assert developer.locations == ["New York, New York, United States"]
    # Month first: 13 is no month.
    assert developer.date_posted == 1794528000
    # A teaser is not the posting's text.
    assert developer.description == ""


def test_zoho_empty_board_is_empty(monkeypatch):
    _serve(monkeypatch, _Reply({"code": "success", "data": []}))
    assert read_zoho(_URL, "Fusion Growth Partners") == []


@pytest.mark.parametrize(
    ("status", "body"),
    [
        (
            403,
            {
                "code": "ORG_NOT_FOUND",
                "message": "There is no organization registered or may inactive",
                "status": "error",
            },
        ),
        (
            404,
            {
                "code": "CAREER_PAGE_NOT_FOUND",
                "message": "career webpage you're trying to access is not found",
                "status": "error",
            },
        ),
        (200, {"code": "error", "data": None}),
    ],
)
def test_zoho_refusal_fails_the_pull(monkeypatch, status, body):
    _serve(monkeypatch, _Reply(body, status))
    with pytest.raises(Exception):  # noqa: B017 - an HTTP error or a refusal both fail
        read_zoho(_URL, "Fusion Growth Partners")


@pytest.mark.parametrize(
    ("url", "listings_url", "slug"),
    [
        # The links the switched-off sources and their careers pages carried,
        # 2026-11-28.
        (
            "https://growwithfusion.zohorecruit.com/jobs/Careers",
            _URL,
            "growwithfusion/Careers",
        ),
        (
            "https://growwithfusion.zohorecruit.com/jobs/Careers/713893000030698109/Virtual-Assistant",
            _URL,
            "growwithfusion/Careers",
        ),
        (
            "https://infoverity.zohorecruit.com/jobs/Infoverity-USA-Careers",
            "https://infoverity.zohorecruit.com/recruit/v2/public/Job_Openings"
            "?pagename=Infoverity-USA-Careers",
            "infoverity/Infoverity-USA-Careers",
        ),
        (
            "https://heroic.zohorecruit.com",
            "https://heroic.zohorecruit.com/recruit/v2/public/Job_Openings?pagename=Careers",
            "heroic/Careers",
        ),
        (
            "https://relpro.zohorecruit.com/recruit/ViewJob.na?digest=H0Ktpz5URKJls59do",
            "https://relpro.zohorecruit.com/recruit/v2/public/Job_Openings?pagename=Careers",
            "relpro/Careers",
        ),
        (
            "https://acme.zohorecruit.eu/jobs/Careers",
            "https://acme.zohorecruit.eu/recruit/v2/public/Job_Openings?pagename=Careers",
            "acme/Careers",
        ),
        (_URL, _URL, "growwithfusion/Careers"),
    ],
)
def test_every_zoho_page_reduces_to_its_listing_call(url, listings_url, slug):
    (board,) = zoho_board_of(url)
    assert board.listings_url == listings_url
    assert board.slug == slug


@pytest.mark.parametrize(
    "url",
    [
        "https://www.zohorecruit.com/",
        "https://zohorecruit.com/jobs/Careers",
        "https://static.zohocdn.com/recruit/embed_careers_site/javascript/v1.1/embed_jobs.js",
        "https://recruit.zoho.com/recruit/login.do",
        "https://careers.heroic.com/jobs/Careers",
    ],
)
def test_a_page_off_a_zoho_tenant_names_no_board(url):
    assert zoho_board_of(url) == ()
