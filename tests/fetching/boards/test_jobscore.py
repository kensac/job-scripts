"""JobScore board behavior over Finalsite's job feed (company code
finalsite) served on 2026-11-28, trimmed to two rows, the keys read and
shortened text."""

from __future__ import annotations

import pytest

from core.fetching import boards
from core.fetching.boards.jobscore import jobscore_board_of, read_jobscore
from tests.fetching.boards.responses import BoardResponse

_URL = "https://careers.jobscore.com/jobs/finalsite/feed.json"


def _job(job_id: str, title: str, slug: str, **extra) -> dict:
    return {
        "id": job_id,
        "title": title,
        "company_name": "Finalsite",
        "company_code": "finalsite",
        "detail_url": (
            f"https://careers.jobscore.com/careers/finalsite/jobs/{slug}-{job_id}?ref=rss&sid=68"
        ),
        "department": "Finance",
        "location": "100% Remote in the U.S",
        "city": "Glastonbury",
        "state": "CT",
        "country": "US",
        "opened_date": "2026-11-02T19:28:35.872Z",
        "description": "<p>WHO WE ARE</p><p>Finalsite is the leading platform for schools.</p>",
        "job_type": "Full Time",
    } | extra


_FEED = {
    "publisher": "JobScore",
    "title": "Finalsite Careers",
    "company_name": "Finalsite",
    "company_code": "finalsite",
    "jobs": [
        _job(
            "dILQkn385gOzwZcdfdt5Kp",
            "\tSr. Manager Financial Planning & Analysis  ",
            "sr-manager-financial-planning-analysis",
        ),
        _job(
            "bAy4cHf1ri-58m-iazFii6",
            "Engineering Manager - Storefront",
            "engineering-manager-storefront",
            location="",
            city="Glastonbury",
            state="CT",
            country="US",
        ),
    ],
    "last_updated": "2026-11-28T19:09:44.878Z",
}


def _serve(monkeypatch, body):
    asked: list[str] = []

    def get(url, **kw):
        asked.append(url)
        return BoardResponse(body)

    monkeypatch.setattr(boards._session, "get", get)
    return asked


def test_jobscore_reads_every_posting_with_its_text(monkeypatch):
    asked = _serve(monkeypatch, _FEED)
    fpa, storefront = read_jobscore(_URL, "Finalsite")
    assert asked == [_URL]
    assert fpa.title == "Sr. Manager Financial Planning & Analysis"
    # The feed's referrer tag is not part of the posting's URL.
    assert fpa.url == (
        "https://careers.jobscore.com/careers/finalsite/jobs/"
        "sr-manager-financial-planning-analysis-dILQkn385gOzwZcdfdt5Kp"
    )
    assert fpa.locations == ["100% Remote in the U.S"]
    assert "leading platform for schools" in fpa.description
    assert fpa.raw is not None and "description" not in fpa.raw
    assert fpa.date_posted == 1793647715
    # A row with no location label is placed by its address.
    assert storefront.locations == ["Glastonbury, CT, US"]


def test_jobscore_empty_feed_is_an_empty_board(monkeypatch):
    _serve(monkeypatch, {**_FEED, "jobs": []})
    assert read_jobscore(_URL, "Finalsite") == []


def test_jobscore_reply_that_is_not_a_feed_fails(monkeypatch):
    _serve(monkeypatch, {"error": "not found"})
    with pytest.raises(ValueError):
        read_jobscore(_URL, "Finalsite")


@pytest.mark.parametrize(
    "url",
    [
        # The links the switched-off sources and their careers pages carried, 2026-11-28.
        "https://careers.jobscore.com/jobs/finalsite",
        "https://careers.jobscore.com/careers/finalsite",
        "https://careers.jobscore.com/careers/finalsite/jobs/"
        "sr-manager-financial-planning-analysis-dILQkn385gOzwZcdfdt5Kp?ref=rss&sid=68",
        "https://widgets.jobscore.com/jobs/finalsite/widget.js",
        _URL,
    ],
)
def test_every_jobscore_page_reduces_to_its_feed(url):
    (board,) = jobscore_board_of(url)
    assert board == (_URL, "finalsite")


@pytest.mark.parametrize(
    "url",
    [
        "https://www.jobscore.com/",
        "https://hire.jobscore.com/images/new/jobscore_logo_embed.png",
        "https://careers.jobscore.com/",
        "https://careers.jobscore.com/apply_flow/applications/go?job_id=dILQkn385gOzwZcdfdt5Kp",
    ],
)
def test_a_jobscore_page_naming_no_company_names_no_board(url):
    assert jobscore_board_of(url) == ()
