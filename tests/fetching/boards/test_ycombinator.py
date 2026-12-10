"""YC company jobs pages over the `data-page` props Porter's and Rippling's
pages served on 2026-11-28, trimmed to the keys read and two or three
postings."""

from __future__ import annotations

import html
import json

import pytest

from core.fetching import client
from core.fetching.boards import formats
from core.fetching.boards.ycombinator import ycombinator_board_of, ycombinator_employer_site
from tests.fetching.boards.responses import BoardResponse

_URL = "https://www.ycombinator.com/companies/porter/jobs"


def _posting(job_id: int, title: str, path: str, place: str, age: str) -> dict:
    return {
        "id": job_id,
        "title": title,
        "url": f"/companies/porter/jobs/{path}",
        "location": place,
        "type": "Full-time",
        "role": "eng",
        "roleSpecificType": "Backend",
        "salaryRange": "$200K - $300K",
        "equityRange": "",
        "minExperience": "3+ years",
        "visa": "Will sponsor",
        "skills": ["Kubernetes"],
        "companyName": "Porter",
        "createdAt": age,
    }


_POSTINGS = [
    _posting(
        92849,
        "Founding Security Engineer",
        "UdlFqlr-founding-security-engineer",
        "New York, NY, US",
        "8 months",
    ),
    # Rippling's rows join a posting's places with " / ".
    _posting(
        81058,
        "DevOps Support Engineer",
        "Fc0Rzny-devops-support-engineer",
        "New York, NY, US / San Francisco, CA, US",
        "about 1 year",
    ),
]


def _page(props: dict) -> str:
    data = html.escape(json.dumps({"component": "CompanyJobsPage", "props": props}), quote=True)
    return f'<html><body><div id="app" data-page="{data}"></div></body></html>'


def _props(postings: list[dict]) -> dict:
    return {
        "company": {
            "id": 13091,
            "slug": "porter",
            "name": "Porter",
            "website": "https://porter.run",
        },
        "jobPostings": postings,
    }


def _serve(monkeypatch, body: str, status: int = 200):
    asked: list[str] = []

    def get(url, **kw):
        asked.append(url)
        return BoardResponse(body, status=status)

    monkeypatch.setattr(client.session, "get", get)
    return asked


def test_a_yc_jobs_page_is_read_from_its_props(monkeypatch):
    asked = _serve(monkeypatch, _page(_props(_POSTINGS)))
    security, devops = formats.fetch_listings(_URL)
    assert formats.kind(_URL) == "ycombinator"
    assert asked == [_URL]
    assert security.company == "Porter"
    assert security.url == (
        "https://www.ycombinator.com/companies/porter/jobs/UdlFqlr-founding-security-engineer"
    )
    assert security.locations == ["New York, NY, US"]
    assert devops.locations == ["New York, NY, US", "San Francisco, CA, US"]
    # A relative, rounded age is not a date.
    assert security.date_posted == 0
    assert security.raw is not None and security.raw["createdAt"] == "8 months"


def test_a_yc_board_needs_no_source_company(monkeypatch):
    _serve(monkeypatch, _page(_props(_POSTINGS)))
    assert "ycombinator" not in formats.NEEDS_COMPANY
    assert "ycombinator" in formats.AUTHORITATIVE
    assert {p.company for p in formats.fetch_listings(_URL, "")} == {"Porter"}


def test_a_company_hiring_nobody_is_an_empty_board(monkeypatch):
    _serve(monkeypatch, _page(_props([])))
    assert formats.fetch_listings(_URL) == []


def test_a_page_without_the_props_fails_the_pull(monkeypatch):
    _serve(monkeypatch, "<html><body>Just a moment...</body></html>")
    with pytest.raises(ValueError, match="not a YC jobs page"):
        formats.fetch_listings(_URL)


def test_an_unknown_company_fails_the_pull(monkeypatch):
    _serve(monkeypatch, "Not Found", status=404)
    with pytest.raises(Exception, match="404"):
        formats.fetch_listings("https://www.ycombinator.com/companies/no-such-co/jobs")


@pytest.mark.parametrize(
    "url",
    [
        # The shapes the switched-off sources stored, 2026-11-28.
        "https://www.ycombinator.com/companies/porter",
        "https://www.ycombinator.com/companies/porter/jobs/UdlFqlr-founding-security-engineer",
        "https://www.workatastartup.com/companies/porter",
        "https://workatastartup.com/companies/porter",
        _URL,
    ],
)
def test_every_yc_company_page_reduces_to_its_jobs_page(url):
    (board,) = ycombinator_board_of(url)
    assert board.listings_url == _URL
    assert board.slug == "porter"


@pytest.mark.parametrize(
    "url",
    [
        # Every company's postings, not one company's board.
        "https://www.ycombinator.com/jobs",
        # A company named by number redirects to its slug, which only the
        # page names.
        "https://www.workatastartup.com/companies/22247",
        "https://www.ycombinator.com/companies",
        "https://example.com/companies/porter/jobs",
    ],
)
def test_a_page_naming_no_yc_company_names_no_board(url):
    assert ycombinator_board_of(url) == ()


def test_the_company_site_is_read_off_its_jobs_page():
    assert ycombinator_employer_site(_URL, _page(_props([]))) == "https://porter.run"
    props = _props([])
    props["company"]["website"] = ""
    assert ycombinator_employer_site(_URL, _page(props)) is None
    assert ycombinator_employer_site(_URL, "<html></html>") is None
