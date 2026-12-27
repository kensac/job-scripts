"""ClearCompany board behavior over the list calls Musco's (site b7275efc)
and Identity Digital's (site ef1471da) career sites answered on 2026-11-28,
trimmed to the keys read and shortened text."""

from __future__ import annotations

import pytest

from core.fetching import client
from core.fetching.boards import clearcompany
from core.fetching.boards.clearcompany import (
    clearcompany_board_of,
    clearcompany_board_on_page,
    read_clearcompany,
)
from core.fetching.boards.common import PartialPull
from tests.fetching.boards.responses import BoardResponse

_SITE = "b7275efc-9cca-0714-50de-696bb4c81e2d"
_URL = f"https://careers-api.clearcompany.com/v1/{_SITE}"

_SALES = {
    "id": "24fadb6d-5d65-88d6-8992-724380520d6f",
    "positionTitle": "Sales Representative (Eastern Connecticut)",
    "description": "<p><strong>Summary</strong></p><ul><li>Grow lighting sales</li></ul>",
    "applyLink": "https://musco.clearcompany.com/careers/jobs/24fadb6d-5d65-88d6-8992-724380520d6f/apply?source=CJB-0",
    "canSelfSchedule": False,
    "location": "New London CT, Norwich CT",
    "departmentName": "Admin & Field Sales",
    "departmentId": "3E187B54-41E2-F5D9-5939-918AE9ABB91A",
    "locations": [
        {"city": "New London", "subdivision": "CT", "country": "US", "isNationwide": False},
        {"city": "Norwich", "subdivision": "CT", "country": "US", "isNationwide": False},
    ],
    "customFieldAnswers": [],
}
# Identity Digital's site shows the posting date; Musco's does not.
_RECRUITER = {
    "id": "aa0ccdd9-49bf-0e3b-92d2-e4eafa9ac50d",
    "positionTitle": "Recruiter & People Team Partner",
    "description": "<p>Partner with hiring managers.</p>",
    "applyLink": "https://identitydigital.clearcompany.com/careers/jobs/aa0ccdd9-49bf-0e3b-92d2-e4eafa9ac50d/apply?source=CJB-0",
    "canSelfSchedule": False,
    "location": "Remote (US)",
    "departmentName": "People Team",
    "officeName": "Unassigned Office",
    "postedDate": "2026-11-25T00:00:00",
    "locations": [
        {"city": None, "subdivision": "", "country": "US", "isNationwide": True},
    ],
    "customFieldAnswers": [],
}
# Atrium Home Services' rows carry no structured places.
_TECHNICIAN = {
    "id": "e4348811-c804-e8d5-a935-d76d673beced",
    "positionTitle": "Electrical Service Technician",
    "description": "<p>Service residential electrical systems.</p>",
    "applyLink": "https://atriumhomeservices.clearcompany.com/careers/jobs/e4348811-c804-e8d5-a935-d76d673beced/apply?source=CJB-0",
    "canSelfSchedule": False,
    "location": "Grand Ledge MI",
    "departmentName": "Electrical",
    "customFieldAnswers": [],
}


def _reply(rows: list[dict], total: int, index: int = 0) -> dict:
    return {
        "results": rows,
        "currentPageIndex": index,
        "totalCount": total,
        "currentPageCount": len(rows),
    }


def _serve(monkeypatch, *pages: dict):
    asked: list[tuple[str, dict]] = []
    replies = iter(pages)

    def get(url, **kw):
        asked.append((url, kw))
        return BoardResponse(next(replies))

    monkeypatch.setattr(client.session, "get", get)
    return asked


def test_clearcompany_reads_a_site_with_its_text(monkeypatch):
    asked = _serve(monkeypatch, _reply([_SALES, _RECRUITER, _TECHNICIAN], 3))
    sales, recruiter, technician = read_clearcompany(_URL, "Musco")
    assert asked == [(_URL, {"params": {"pageIndex": "0", "pageSize": "1000"}})]
    assert sales.url == (
        "https://musco.clearcompany.com/careers/jobs/24fadb6d-5d65-88d6-8992-724380520d6f"
    )
    assert sales.company == "Musco"
    assert sales.locations == ["New London, CT, US", "Norwich, CT, US"]
    assert "Grow lighting sales" in sales.description
    assert sales.date_posted == 0
    # A nationwide posting names no city; the summary line spells it.
    assert recruiter.locations == ["Remote (US)"]
    assert recruiter.date_posted == 1795564800
    assert technician.locations == ["Grand Ledge MI"]


def test_clearcompany_pages_until_the_count(monkeypatch):
    monkeypatch.setattr(clearcompany, "_CLEARCOMPANY_PAGE", 2)
    asked = _serve(monkeypatch, _reply([_SALES, _RECRUITER], 3), _reply([_TECHNICIAN], 3, 1))
    assert len(read_clearcompany(_URL, "Musco")) == 3
    assert [kw["params"]["pageIndex"] for _, kw in asked] == ["0", "1"]


def test_clearcompany_page_short_of_the_count_is_partial(monkeypatch):
    monkeypatch.setattr(clearcompany, "_CLEARCOMPANY_PAGE", 2)
    _serve(monkeypatch, _reply([_SALES], 3))
    with pytest.raises(PartialPull) as pulled:
        read_clearcompany(_URL, "Musco")
    assert len(pulled.value.postings) == 1


def test_clearcompany_walk_that_skips_a_row_as_the_count_drops_is_partial(monkeypatch):
    """A posting closed mid-pull moves every later row up one and lowers the
    count with it, so only the first page's count shows the row skipped."""
    monkeypatch.setattr(clearcompany, "_CLEARCOMPANY_PAGE", 2)
    _serve(monkeypatch, _reply([_SALES, _RECRUITER], 4), _reply([_TECHNICIAN], 3, 1))
    with pytest.raises(PartialPull) as pulled:
        read_clearcompany(_URL, "Musco")
    assert len(pulled.value.postings) == 3


def test_clearcompany_empty_site_is_empty(monkeypatch):
    _serve(monkeypatch, _reply([], 0))
    assert read_clearcompany(_URL, "Musco") == []


@pytest.mark.parametrize(
    "url",
    [
        # The script an employer's page loads (Trideum, Identity Digital, 2026-11-28).
        f"https://careers-content.clearcompany.com/js/v1/career-site.js?siteId={_SITE}",
        f"https://careers-content.clearcompany.com/js/v1/career-site.js?siteId={_SITE.upper()}",
        f"https://careers-api.clearcompany.com/v1/settings/{_SITE}",
        f"https://careers-api.clearcompany.com/v1/{_SITE}/24fadb6d-5d65-88d6-8992-724380520d6f?source=CJB-0",
        _URL,
    ],
)
def test_every_clearcompany_url_naming_a_site_reduces_to_its_list(url):
    (board,) = clearcompany_board_of(url)
    assert board.listings_url == _URL
    assert board.slug == _SITE


@pytest.mark.parametrize(
    "url",
    [
        "https://careers-content.clearcompany.com/js/v1/career-site.js?hosted=true",
        "https://apply.clearcompany.com/musco",
        "https://musco.clearcompany.com/careers/portal",
        "https://musco.hrmdirect.com/employment/job-openings.php",
        "https://www.clearcompany.com/",
    ],
)
def test_a_clearcompany_url_without_a_site_names_no_board(url):
    assert clearcompany_board_of(url) == ()


# The hosted page apply.clearcompany.com/musco served on 2026-11-28, where
# musco.hrmdirect.com redirects, trimmed to the script tag.
_HOSTED = (
    '<div class="cc-wrap cc-widget" id="cc-widget">'
    '<script src="https://careers-content.clearcompany.com/js/v1/career-site.js?hosted=true" '
    f'data-site-id="{_SITE}" data-default-source="CJB-0"></script></div>'
)


def test_a_hosted_career_page_names_its_site():
    (board,) = clearcompany_board_on_page("https://apply.clearcompany.com/musco", _HOSTED)
    assert board.listings_url == _URL


def test_a_site_id_without_the_career_site_script_names_no_board():
    page = f'<div data-site-id="{_SITE}"></div>'
    assert clearcompany_board_on_page("https://example.com/careers", page) == ()
